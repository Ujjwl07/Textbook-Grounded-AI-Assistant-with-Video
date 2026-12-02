"""Talking cartoon teacher in the corner of the video.

Mouth shapes come from Rhubarb Lip Sync (free, CPU-only), which turns the
narration audio into timed mouth cues A-H/X. Set RHUBARB_PATH to rhubarb.exe.
Without Rhubarb the mouth follows the loudness of the audio instead, so the
avatar still talks, just less precisely.

The character is drawn here with PIL (no third-party artwork), once per
mouth/eye state, and pasted onto every frame with a small idle head bob and
blinks.
"""

import json
import logging
import math
import os
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)

SS = 4  # supersampling for smooth edges

SKIN = (241, 194, 160)
SKIN_SHADE = (222, 168, 132)
HAIR = (43, 30, 26)
SHIRT = (245, 245, 245)
BLAZER = (38, 70, 120)
LIPS = (176, 72, 72)
MOUTH_IN = (90, 24, 30)
TEETH = (255, 255, 255)
TONGUE = (214, 96, 96)
OUTLINE = (40, 28, 24)


# -- lip-sync cues --------------------------------------------------------

def rhubarb_path():
    p = os.environ.get("RHUBARB_PATH", "").strip()
    return p if p and os.path.exists(p) else None


def _to_wav(audio_path, wav_path):
    import imageio_ffmpeg

    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", audio_path,
                    "-ac", "1", "-ar", "16000", wav_path], check=True)


def _loudness_cues(wav_path, step=0.06):
    """Fallback: open the mouth by loudness when Rhubarb is unavailable."""
    import wave

    with wave.open(wav_path) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
    hop = max(1, int(rate * step))
    rms = np.array([np.sqrt(np.mean(data[i:i + hop] ** 2)) for i in range(0, len(data), hop)] or [0.0])
    peak = np.percentile(rms, 95) or 1.0
    cues = []
    for i, v in enumerate(rms / peak):
        shape = "X" if v < 0.12 else "B" if v < 0.35 else "C" if v < 0.65 else "D"
        cues.append({"start": i * step, "end": (i + 1) * step, "value": shape})
    return cues


def mouth_cues(audio_path, dialog_text=""):
    """Return [{start, end, value}] mouth cues for the audio file."""
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "a.wav")
        _to_wav(audio_path, wav)
        exe = rhubarb_path()
        if exe:
            # "phonetic" is ~5x faster than the default English recognizer
            # (1.8s vs 10s for 8s of speech); set RHUBARB_RECOGNIZER=pocketSphinx
            # for slightly better English accuracy.
            recognizer = os.environ.get("RHUBARB_RECOGNIZER", "phonetic")
            result = os.path.join(tmp, "cues.json")
            cmd = [exe, "-r", recognizer, "-f", "json", "-o", result, wav]
            if dialog_text and recognizer == "pocketSphinx":
                dialog = os.path.join(tmp, "d.txt")
                with open(dialog, "w", encoding="utf-8") as f:
                    f.write(dialog_text)
                cmd[1:1] = ["-d", dialog]
            try:
                subprocess.run(cmd, capture_output=True, timeout=180, check=True)
                with open(result, encoding="utf-8") as f:
                    return json.load(f)["mouthCues"]
            except Exception:
                logger.warning("Rhubarb failed; using loudness lip-sync", exc_info=True)
        return _loudness_cues(wav)


# -- drawing --------------------------------------------------------------

def _mouth(d, cx, cy, s, shape):
    """Draw one Rhubarb mouth shape centred at (cx, cy); s = unit size."""
    def ell(w, h, fill, outline=LIPS, width=None):
        d.ellipse([cx - w, cy - h, cx + w, cy + h], fill=fill, outline=outline, width=width or int(s * 0.5))

    if shape in ("A", "X"):                      # closed (M/B/P) / resting smile
        if shape == "X":
            d.arc([cx - 7 * s, cy - 5 * s, cx + 7 * s, cy + 3 * s], 20, 160, fill=LIPS, width=int(s * 1.2))
        else:
            d.line([cx - 6 * s, cy, cx + 6 * s, cy], fill=LIPS, width=int(s * 1.6))
    elif shape == "B":                           # slightly open, teeth (K/S/T)
        ell(7 * s, 2.6 * s, MOUTH_IN)
        d.rectangle([cx - 5.5 * s, cy - 2.2 * s, cx + 5.5 * s, cy - 0.4 * s], fill=TEETH)
    elif shape == "C":                           # open (EH/AE)
        ell(7 * s, 4.2 * s, MOUTH_IN)
        d.rectangle([cx - 5 * s, cy - 3.8 * s, cx + 5 * s, cy - 2.2 * s], fill=TEETH)
    elif shape == "D":                           # wide open (AA)
        ell(8 * s, 6 * s, MOUTH_IN)
        d.rectangle([cx - 5.5 * s, cy - 5.6 * s, cx + 5.5 * s, cy - 3.8 * s], fill=TEETH)
        d.ellipse([cx - 4.5 * s, cy + 1.5 * s, cx + 4.5 * s, cy + 5.5 * s], fill=TONGUE)
    elif shape == "E":                           # rounded (AO/ER)
        ell(5.5 * s, 4.5 * s, MOUTH_IN)
    elif shape == "F":                           # puckered (UW/OO/W)
        ell(3.2 * s, 3.2 * s, MOUTH_IN, width=int(s * 1.4))
    elif shape == "G":                           # F/V: teeth on lower lip
        ell(6.5 * s, 2.4 * s, MOUTH_IN)
        d.rectangle([cx - 5 * s, cy - 2.2 * s, cx + 5 * s, cy + 0.4 * s], fill=TEETH)
    elif shape == "H":                           # L: tongue up
        ell(7 * s, 4.2 * s, MOUTH_IN)
        d.ellipse([cx - 3 * s, cy - 3.5 * s, cx + 3 * s, cy + 0.5 * s], fill=TONGUE)
    else:
        _mouth(d, cx, cy, s, "X")


def draw_teacher(size, accent, mouth="X", eyes_closed=False):
    """Return an RGBA PIL image of the teacher inside a round badge."""
    W = size * SS
    s = W / 100.0                      # 1 unit = 1% of the badge
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # badge: accent ring + soft backdrop
    d.ellipse([0, 0, W - 1, W - 1], fill=tuple(accent[:3]) + (255,))
    d.ellipse([3 * s, 3 * s, W - 3 * s, W - 3 * s], fill=(232, 240, 250, 255))

    # everything below is clipped to the inner circle
    body = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    b = ImageDraw.Draw(body)
    cx = W / 2
    # shoulders: blazer + shirt collar
    b.ellipse([cx - 40 * s, 74 * s, cx + 40 * s, 140 * s], fill=BLAZER)
    b.polygon([(cx - 10 * s, 74 * s), (cx + 10 * s, 74 * s), (cx, 92 * s)], fill=SHIRT)
    # neck
    b.rectangle([cx - 7 * s, 62 * s, cx + 7 * s, 78 * s], fill=SKIN_SHADE)
    # hair back
    b.ellipse([cx - 25 * s, 14 * s, cx + 25 * s, 66 * s], fill=HAIR)
    b.ellipse([cx + 12 * s, 8 * s, cx + 28 * s, 24 * s], fill=HAIR)          # bun
    # ears + face
    b.ellipse([cx - 24 * s, 38 * s, cx - 16 * s, 50 * s], fill=SKIN_SHADE)
    b.ellipse([cx + 16 * s, 38 * s, cx + 24 * s, 50 * s], fill=SKIN_SHADE)
    b.ellipse([cx - 19 * s, 20 * s, cx + 19 * s, 68 * s], fill=SKIN)
    # fringe
    b.pieslice([cx - 21 * s, 16 * s, cx + 21 * s, 50 * s], 180, 360, fill=HAIR)
    b.ellipse([cx - 4 * s, 24 * s, cx + 20 * s, 38 * s], fill=SKIN)
    # eyes
    ey = 44 * s
    for ex in (cx - 8 * s, cx + 8 * s):
        if eyes_closed:
            b.arc([ex - 3.5 * s, ey - 2 * s, ex + 3.5 * s, ey + 2.5 * s], 0, 180, fill=OUTLINE, width=int(s * 1.1))
        else:
            b.ellipse([ex - 3 * s, ey - 3 * s, ex + 3 * s, ey + 3 * s], fill=(255, 255, 255))
            b.ellipse([ex - 1.8 * s, ey - 1.8 * s, ex + 1.8 * s, ey + 1.8 * s], fill=OUTLINE)
            b.ellipse([ex - 0.4 * s, ey - 1.4 * s, ex + 0.6 * s, ey - 0.4 * s], fill=(255, 255, 255))
        # glasses
        b.rounded_rectangle([ex - 6 * s, ey - 4.5 * s, ex + 6 * s, ey + 4.5 * s], radius=2.5 * s,
                            outline=OUTLINE, width=int(s * 0.9))
        # brows
        b.line([ex - 4 * s, ey - 7 * s, ex + 4 * s, ey - 7.6 * s], fill=HAIR, width=int(s * 1.3))
    b.line([cx - 2 * s, ey, cx + 2 * s, ey], fill=OUTLINE, width=int(s * 0.9))  # bridge
    # nose + cheeks
    b.arc([cx - 2.5 * s, 47 * s, cx + 2.5 * s, 54 * s], 300, 60, fill=SKIN_SHADE, width=int(s * 1.0))
    b.ellipse([cx - 15 * s, 52 * s, cx - 9 * s, 56 * s], fill=(244, 170, 160))
    b.ellipse([cx + 9 * s, 52 * s, cx + 15 * s, 56 * s], fill=(244, 170, 160))
    _mouth(b, cx, 59 * s, s * 0.85, mouth)

    mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(mask).ellipse([3 * s, 3 * s, W - 3 * s, W - 3 * s], fill=255)
    img.paste(body, (0, 0), Image.composite(body, Image.new("RGBA", (W, W)), mask))
    return img.resize((size, size), Image.LANCZOS)


# -- per-frame overlay ------------------------------------------------------

class AvatarOverlay:
    BLINK_EVERY, BLINK_LEN = 3.6, 0.13

    def __init__(self, cues, size, accent, position):
        self.cues = cues or []
        self.starts = [c["start"] for c in self.cues]
        self.size = size
        self.accent = accent
        self.x, self.y = position
        self._sprites = {}

    def _sprite(self, mouth, closed):
        key = (mouth, closed)
        if key not in self._sprites:
            im = draw_teacher(self.size, self.accent, mouth, closed)
            arr = np.asarray(im).astype(np.float32)
            self._sprites[key] = (arr[..., :3], arr[..., 3:4] / 255.0)
        return self._sprites[key]

    def mouth_at(self, t):
        import bisect

        i = bisect.bisect_right(self.starts, t) - 1
        if 0 <= i < len(self.cues) and t < self.cues[i]["end"]:
            return self.cues[i]["value"]
        return "X"

    def apply(self, frame, t):
        mouth = self.mouth_at(t)
        closed = (t % self.BLINK_EVERY) < self.BLINK_LEN
        rgb, a = self._sprite(mouth, closed)
        talking = mouth not in ("X", "A")
        bob = int(round(2.0 * math.sin(2 * math.pi * t / 1.6))) if talking else 0
        h, w = frame.shape[:2]
        x0, y0 = self.x, self.y + bob
        x1, y1 = min(w, x0 + self.size), min(h, y0 + self.size)
        if x1 <= x0 or y1 <= y0:
            return frame
        out = frame.copy() if not frame.flags.writeable else frame
        region = out[y0:y1, x0:x1].astype(np.float32)
        sr, sa = rgb[:y1 - y0, :x1 - x0], a[:y1 - y0, :x1 - x0]
        out[y0:y1, x0:x1] = (region * (1 - sa) + sr * sa).astype(np.uint8)
        return out


def avatar_position(size_canvas, avatar_size):
    """Bottom-right, clear of the centred subtitle band."""
    w, h = size_canvas
    if h > w:   # portrait: top-right corner, above the flow strip, clear of the visual panel
        return w - avatar_size - 24, 22
    return w - avatar_size - 24, h - avatar_size - 6


def add_avatar(clip, cues, canvas_size, accent):
    w, h = canvas_size
    size = 112
    overlay = AvatarOverlay(cues, size, accent, avatar_position(canvas_size, size))
    return clip.fl(lambda gf, t: overlay.apply(gf(t), t))
