"""Edge-TTS narration generator with word-boundary timestamps (Pallika).

Pipeline per scene:
    raw script text
      -> text_preprocessor.preprocess()   (subject-aware notation expansion)
      -> edge_tts.Communicate.stream()    (audio + WordBoundary events)
      -> audio_processor.process_audio_file()  (high-pass, trim, normalise)
      -> word boundaries shifted by the trimmed lead-in

The final shift matters: Edge-TTS timestamps are relative to the *untrimmed*
audio, so without it the karaoke subtitles drift ahead by the lead-in length.
"""

import asyncio
import logging
import shutil
import subprocess
import sys
import tempfile

from aiohttp import ClientConnectionError

import edge_tts
from edge_tts.exceptions import NoAudioReceived

from app.core.config import get_settings
from app.tts.audio_processor import process_audio_file, shift_word_boundaries
from app.tts.text_preprocessor import preprocess
from app.tts.tts_config import VOICE_MAP, get_voice_config

logger = logging.getLogger(__name__)

# The Edge speech service sometimes closes a request without sending audio
# (NoAudioReceived) for text it synthesises fine a moment later. One such
# blip used to abort the whole video, so each scene is retried.
SYNTHESIS_ATTEMPTS = 4
RETRY_BASE_DELAY_SECONDS = 1.0


def _mac_narration(text, output_path, pace):
    from pydub import AudioSegment
    from app.tts.sarvam import estimate_word_times

    with tempfile.TemporaryDirectory() as directory:
        audio = f"{directory}/voice.aiff"
        subprocess.run(["say", "-v", "Samantha", "-r", str(round(175 * pace)), "-o", audio, "-f", "-"],
                       input=text, text=True, check=True, timeout=120)
        clip = AudioSegment.from_file(audio)
        if len(clip) == 0:
            raise RuntimeError("The local speech synthesizer produced empty audio.")
        clip.export(output_path, format="mp3").close()
        return estimate_word_times(text, 0, len(clip) / 1000)


class TTSGenerator:
    def __init__(self, postprocess: bool = None):
        self.settings = get_settings()
        self.postprocess = (
            self.settings.audio_postprocess_enabled if postprocess is None else postprocess
        )

    def _preprocess_for_tts(self, text: str, subject: str) -> str:
        """Subject-aware normalisation of the script before synthesis."""
        config = get_voice_config(subject)
        return preprocess(text, subject, emphasis_words=config.get("emphasis_words"))

    @staticmethod
    async def _synthesize(text: str, config: dict, output_path: str) -> list:
        """One Edge-TTS request; returns the word boundaries, audio in ``output_path``."""
        communicate = edge_tts.Communicate(
            text=text,
            voice=config["voice"],
            rate=config["rate"],
            pitch=config["pitch"],
            boundary="WordBoundary",
        )

        word_boundaries = []
        with open(output_path, "wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_file.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    # Offset and duration are in 100-nanosecond units (ticks).
                    start_sec = chunk["offset"] * 1e-7
                    duration_sec = chunk["duration"] * 1e-7
                    word_boundaries.append({
                        "word": chunk["text"],
                        "start": start_sec,
                        "end": start_sec + duration_sec,
                        "duration": duration_sec,
                    })
        return word_boundaries

    async def generate_scene_audio(self, text: str, subject: str, output_path: str,
                                   language: str = "en-IN", pace: float = 1.0) -> dict:
        """Voice one scene. English uses Edge-TTS with exact word timings; Hindi
        and Punjabi (``text`` already translated) use Sarvam's Bulbul v3 voice,
        with word times estimated from word length. ``pace`` is 0.8, 1 or 1.25."""
        subject_key = (subject or "physics").lower()
        if subject_key not in VOICE_MAP:
            subject_key = "physics"

        if language and language != "en-IN":
            return await self._generate_sarvam(text, subject_key, output_path, language, pace)

        config = get_voice_config(subject_key)
        if pace and abs(pace - 1.0) > 1e-6:
            # Edge rates are relative percentages: "-5%" at 1.25x becomes "+20%".
            base = int(str(config["rate"]).rstrip("%") or 0)
            config["rate"] = f"{base + round((pace - 1.0) * 100):+d}%"
        text_processed = self._preprocess_for_tts(text, subject_key)

        word_boundaries = []
        for attempt in range(1, SYNTHESIS_ATTEMPTS + 1):
            try:
                word_boundaries = await self._synthesize(
                    text_processed, config, output_path
                )
                break
            except (NoAudioReceived, ClientConnectionError, asyncio.TimeoutError):
                if attempt == SYNTHESIS_ATTEMPTS:
                    if sys.platform == "darwin" and shutil.which("say"):
                        word_boundaries = await asyncio.to_thread(_mac_narration, text_processed, output_path, pace)
                        config = {**config, "voice": "macOS/Samantha"}
                        break
                    return await self._generate_sarvam(text_processed, subject_key, output_path, "en-IN", pace)
                delay = RETRY_BASE_DELAY_SECONDS * 2 ** (attempt - 1)
                logger.warning(
                    "Edge-TTS returned no audio (attempt %s/%s), retrying in %.1fs",
                    attempt, SYNTHESIS_ATTEMPTS, delay,
                )
                await asyncio.sleep(delay)

        audio_metrics = {"applied": False, "leading_trim_seconds": 0.0}
        if self.postprocess:
            audio_metrics = process_audio_file(
                output_path,
                target_lufs=self.settings.audio_target_lufs,
                silence_threshold_db=self.settings.audio_silence_threshold_db,
            )
            trimmed = audio_metrics.get("leading_trim_seconds", 0.0)
            if trimmed:
                word_boundaries = shift_word_boundaries(word_boundaries, trimmed)
            if audio_metrics.get("reason"):
                logger.debug("Audio post-processing skipped: %s", audio_metrics["reason"])

        return {
            "audio_path": output_path,
            "word_boundaries": word_boundaries,
            "voice": config["voice"],
            "subject": subject_key,
            "processed_text": text_processed,
            "audio_metrics": audio_metrics,
        }

    async def _generate_sarvam(self, text, subject_key, output_path, language, pace) -> dict:
        from app.tts import sarvam

        duration = await sarvam.synthesize(text, language, subject_key, pace, output_path)
        audio_metrics = {"applied": False, "leading_trim_seconds": 0.0}
        if self.postprocess:
            audio_metrics = process_audio_file(
                output_path,
                target_lufs=self.settings.audio_target_lufs,
                silence_threshold_db=self.settings.audio_silence_threshold_db,
            )
            try:  # measure the processed file: trimming changes its length
                from pydub import AudioSegment
                duration = len(AudioSegment.from_file(output_path)) / 1000.0
            except Exception:
                duration = max(0.1, duration - float(audio_metrics.get("leading_trim_seconds", 0.0) or 0.0))
        return {
            "audio_path": output_path,
            "word_boundaries": sarvam.estimate_word_times(text, 0.0, duration),
            "voice": f"bulbul:v3/{sarvam.SPEAKERS.get(subject_key, sarvam.DEFAULT_SPEAKER)}",
            "subject": subject_key,
            "processed_text": text,
            "audio_metrics": audio_metrics,
            "duration": duration,
        }
