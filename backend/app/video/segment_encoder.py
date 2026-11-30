"""Parallel per-segment encoding.

Each segment (intro, every scene, outro) shares no state with the others, so it
is rendered and encoded in its own process and the resulting MP4 files are
joined with FFmpeg's concat demuxer without re-encoding. MoviePy builds every
frame in single-threaded Python, so this is what lets generation use all cores.
"""

import logging
import os
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

import numpy as np

logger = logging.getLogger(__name__)

AUDIO_FPS = 44100


def _silence(duration):
    from moviepy.editor import AudioClip

    def make_frame(t):
        if np.ndim(t) == 0:
            return np.zeros(2)
        return np.zeros((len(t), 2))

    return AudioClip(make_frame, duration=duration, fps=AUDIO_FPS)


def _with_panel(job, duration):
    """The slide with its Manim frames composited into the visual panel."""
    from PIL import Image
    from moviepy.editor import VideoClip

    base = Image.open(job["base_path"]).convert("RGB")
    frames, origin, fps = job["panel_frames"], tuple(job["panel_origin"]), job["fps"]
    last = {}

    def make_frame(t):
        path = frames[min(len(frames) - 1, int(t * fps + 1e-6))]
        if last.get("path") != path:
            img = base.copy()
            with Image.open(path) as panel:
                panel = panel.convert("RGBA")
                img.paste(panel, origin, panel)
            last.update(path=path, frame=np.array(img))
        return last["frame"]

    return VideoClip(make_frame, duration=duration)


def encode_segment(job: dict) -> str:
    """Render one segment to job['out_path']. Runs in a worker process."""
    from moviepy.editor import AudioFileClip, ImageClip
    from app.video.animation_engine import apply_fade_in_out, apply_ken_burns, apply_scene_animation
    from app.video.subtitle_engine import SubtitleEngine

    duration = job["duration"]
    size = tuple(job["size"])
    clip = ImageClip(job["slide_path"], duration=duration)

    if job["kind"] == "bookend":
        from app.video.subtitle_engine import _fit_center

        w, h = size
        # Ken Burns enlarges the frame past the canvas; centre-crop it back to
        # exactly w x h, otherwise FFmpeg receives mis-sized frames (garbled video).
        zoomed = apply_ken_burns(clip, duration)
        clip = zoomed.fl(lambda gf, t: _fit_center(gf(t), w, h))
        clip.size = (w, h)
        clip = clip.set_audio(_silence(duration))
        clip = apply_fade_in_out(clip, fade_in_duration=0.5, fade_out_duration=0.5)
        audio = None
    else:
        if job.get("panel_frames"):
            clip = _with_panel(job, duration)
        clip = apply_scene_animation(clip, job.get("animation_type"), duration, size=size)
        if job.get("word_boundaries"):
            if job.get("portrait"):
                # Same settings as VideoAssembler.subtitle_engine_portrait.
                engine = SubtitleEngine(font_size=30, max_width=600, band_height=150, max_lines=3,
                                        language=job.get("caption_language", "en-IN"))
                engine.band_margin_bottom = 70
            else:
                engine = SubtitleEngine(language=job.get("caption_language", "en-IN"))
            clip = engine.burn_onto(clip, job["word_boundaries"], duration, size=size)
        if job.get("avatar"):
            from app.video.avatar import add_avatar, mouth_cues

            # Talking teacher, lip-synced to this scene. Never worth losing a video.
            try:
                clip = add_avatar(clip, mouth_cues(job["audio_path"], job.get("narration", "")),
                                  size, job["accent"])
            except Exception as e:
                logger.warning("Teacher avatar skipped: %s", e)
        from moviepy.editor import CompositeAudioClip

        audio = AudioFileClip(job["audio_path"])
        # The slide may be held past the narration; pad with silence rather than
        # reading beyond the end of the audio file.
        track = CompositeAudioClip([_silence(duration), audio.set_duration(min(audio.duration, duration))])
        clip = clip.set_duration(duration).set_audio(track.set_duration(duration))
        clip = apply_fade_in_out(clip, fade_in_duration=0.3, fade_out_duration=0.3)

    clip.set_duration(duration).write_videofile(
        job["out_path"],
        fps=job["fps"],
        codec="libx264",
        audio_codec="aac",
        audio_fps=AUDIO_FPS,
        preset=job["preset"],
        threads=job["threads"],
        ffmpeg_params=["-pix_fmt", "yuv420p", "-ac", "2"],
        verbose=False,
        logger=None,
    )
    clip.close()
    if audio is not None:
        audio.close()
    return job["out_path"]


def encode_segments_parallel(jobs: list, max_workers: int) -> list:
    # OpenBLAS reserves memory per thread in every process; frames need only one.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    try:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            return list(pool.map(encode_segment, jobs))
    except (BrokenProcessPool, MemoryError):
        if max_workers <= 2:
            raise
        logger.warning("Encoding ran out of memory with %s processes; retrying with 2", max_workers)
        with ProcessPoolExecutor(max_workers=2) as pool:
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
