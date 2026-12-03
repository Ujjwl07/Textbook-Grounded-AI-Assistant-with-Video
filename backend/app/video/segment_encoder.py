"""Fast per-segment encoding.

Each segment (intro, every scene, outro) is independent. Frames are composed
with numpy and piped straight into FFmpeg, one thread per segment, and the
segments are joined without re-encoding. MoviePy needed a Python process (and
hundreds of MB) per segment and built every frame from scratch; here only the
parts of a frame that changed are redrawn, and all segments share one process.
"""

import logging
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

AUDIO_FPS = 44100
FADE_SECONDS = 0.3
SLIDE_SECONDS = 0.5

logger = logging.getLogger(__name__)


def _ease_out_cubic(p):
    return 1.0 - (1.0 - min(1.0, max(0.0, p))) ** 3


def _image(path, size):
    with Image.open(path) as img:
        img = img.convert("RGB")
        if img.size != tuple(size):
            img = img.resize(tuple(size), Image.LANCZOS)
        return np.array(img)


class _Frames:
    """Composes the segment's frame at any time, reusing what did not change."""

    def __init__(self, job):
        self.job, self.size = job, tuple(job["size"])
        self.panel = job.get("panel_frames") or []
        self.base = _image(job["base_path"] if self.panel else job["slide_path"], self.size)
        self.layout = self.avatar = None
        if job["kind"] == "scene":
            self._overlays()
        self._panel_index, self._with_panel = None, self.base
        self._key, self._frame = None, None

    def _overlays(self):
        job = self.job
        if job.get("word_boundaries"):
            from app.video.subtitle_engine import SubtitleEngine

            if job.get("portrait"):
                # Same settings as VideoAssembler.subtitle_engine_portrait.
                engine = SubtitleEngine(font_size=30, max_width=600, band_height=150, max_lines=3,
                                        language=job.get("caption_language", "en-IN"))
                engine.band_margin_bottom = 70
            else:
                engine = SubtitleEngine(language=job.get("caption_language", "en-IN"))
            self.layout = engine.build_layout(job["word_boundaries"], self.size)
        if job.get("avatar"):
            # Talking teacher, lip-synced to this scene. Never worth losing a video.
            try:
                from app.video.avatar import AvatarOverlay, avatar_position, mouth_cues

                px = 112
                self.avatar = AvatarOverlay(mouth_cues(job["audio_path"], job.get("narration", "")), px,
                                            job["accent"], avatar_position(self.size, px))
            except Exception as exc:
                logger.warning("Teacher avatar skipped: %s", exc)

    def _panel_at(self, t):
        if self.job.get("vector_scene"):
            from app.video.vector_scene import frame
            self._panel_index = t
            return frame(self.size, self.job["vector_scene"], t / self.job["duration"])
        if self.job.get("motion_diagram"):
            from app.video.concept_motion import frame
            self._panel_index = t
            return frame(self.size, self.job["motion_diagram"], t / self.job["duration"])
        if "flower_stage" in self.job:
            from app.video.flower_scene import frame
            self._panel_index = t
            return frame(self.size, self.job["flower_stage"], t / self.job["duration"])
        if "electro_stage" in self.job:
            from app.video.electrostatics import frame
            self._panel_index = t
            return frame(self.size, self.job["electro_stage"], t / self.job["duration"])
        if self.job.get("work_diagram"):
            from app.video.work_scene import angle_at, draw_frame
            angle = angle_at(t, self.job["duration"], self.job.get("voice_words", []))
            if angle != self._panel_index:
                self._panel_index = angle
                self._with_panel = draw_frame(self.size, angle)
            return self._with_panel
        if self.job.get("builds"):
            cue, path = next(entry for entry in reversed(self.job["builds"]) if entry[0] <= t)
            if self._panel_index != cue:
                self._panel_index = cue
                self._with_panel = _image(path, self.size)
            return self._with_panel
        if not self.panel:
            return self.base
        i = min(len(self.panel) - 1, int(t * self.job["panel_fps"] + 1e-6))
        if i != self._panel_index:
            frame = self.base.copy()
            x, y = self.job["panel_origin"]
            with Image.open(self.panel[i]) as img:
                part = np.array(img.convert("RGBA"))
            h = min(part.shape[0], frame.shape[0] - y)
            w = min(part.shape[1], frame.shape[1] - x)
            part = part[:h, :w]
            alpha = part[..., 3:4].astype(np.uint16)
            region = frame[y:y + h, x:x + w].astype(np.uint16)
            frame[y:y + h, x:x + w] = ((part[..., :3] * alpha + region * (255 - alpha)) // 255).astype(np.uint8)
            self._panel_index, self._with_panel = i, frame
        return self._with_panel

    def at(self, t):
        base = self._panel_at(t)
        words = self.layout.resolve(t) if self.layout else None
        face = None
        if self.avatar:
            mouth = self.avatar.mouth_at(t)
            blink = (t % self.avatar.BLINK_EVERY) < self.avatar.BLINK_LEN
            # The head bobs while talking, so only a resting face can be reused.
            face = (mouth, blink, round(t, 3) if mouth not in ("X", "A") else None)
        key = (self._panel_index, words, face)
        if key == self._key:
            return self._frame
        frame = base.copy()
        if self.layout:
            y0, y1 = self.layout.band_y, self.layout.band_y + self.layout.band_h
            band = frame[y0:y1].astype(np.float32)
            frame[y0:y1] = (self.layout.band_premultiplied(*words)
                            + band * self.layout.inv_alpha_for(words[1])).astype(np.uint8)
        if self.avatar:
            frame = self.avatar.apply(frame, t)
        self._key, self._frame = key, frame
        return frame


def _transition(frame, t, duration, slide_in):
    if slide_in and t < SLIDE_SECONDS:
        # The new slide wipes in over its own dark background.
        w = frame.shape[1]
        offset = int(round(w * (1.0 - _ease_out_cubic(t / SLIDE_SECONDS))))
        if offset > 0:
            out = np.empty_like(frame)
            out[:] = frame[-1, -1] // 3
            out[:, offset:] = frame[:, :w - offset]
            return out
    elif not slide_in and t < FADE_SECONDS:
        return (frame * (t / FADE_SECONDS)).astype(np.uint8)
    left = duration - t
    if left < FADE_SECONDS:
        return (frame * max(0.0, left / FADE_SECONDS)).astype(np.uint8)
    return frame


def encode_segment(job: dict) -> str:
    """Render one segment to job['out_path']."""
    import imageio_ffmpeg

    w, h = job["size"]
    fps, duration = job["fps"], job["duration"]
    total = max(1, int(round(duration * fps)))
    duration = total / fps
    audio = (["-i", job["audio_path"], "-af", "apad"] if job["kind"] == "scene" else
             ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_FPS}:cl=stereo"])
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", *audio,
           "-map", "0:v", "-map", "1:a", "-t", f"{duration:.4f}",
           "-c:v", "libx264", "-preset", job["preset"], "-threads", str(job["threads"]), "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-ar", str(AUDIO_FPS), "-ac", "2", job["out_path"]]
    frames = _Frames(job)
    slide_in = job["kind"] == "scene" and job.get("animation_type") == "slide_left"
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err)
        try:
            for i in range(total):
                t = i / fps
                proc.stdin.write(_transition(frames.at(t), t, duration, slide_in))
            proc.stdin.close()
            proc.wait(timeout=120)
        except (BrokenPipeError, OSError):
            proc.wait(timeout=30)
        except BaseException:
            proc.kill()
            raise
        if proc.returncode:
            err.seek(0)
            raise RuntimeError("FFmpeg failed: " + err.read().decode("utf-8", "replace")[-500:])
    return job["out_path"]


def encode_segments_parallel(jobs: list, max_workers: int) -> list:
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return list(pool.map(encode_segment, jobs))


def concat_without_reencode(paths: list, output_path: str) -> None:
    import imageio_ffmpeg

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
        for p in paths:
            f.write("file '%s'\n" % os.path.abspath(p).replace("\\", "/"))
        list_file = f.name
    try:
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", list_file, "-c", "copy", "-movflags", "+faststart", output_path],
            check=True,
        )
    finally:
        os.remove(list_file)
