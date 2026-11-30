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


_TRAILING = set(",.!?;:'\")]}…—-")
_LEADING = set("\"'([{¿¡")
_SEARCH_WINDOW = 40


def restore_punctuation(word_boundaries: list, spoken_text: str) -> list:
    """Put the script's punctuation back on the subtitle words.

    Edge-TTS WordBoundary events carry only the spoken word ("students"), never
    the comma or full stop after it, so burned-in subtitles lost all
    punctuation. Each word is located in the exact text that was spoken and
    takes the punctuation touching it there ("students!"). Words that cannot be
    found nearby are left unchanged, so timing is never affected.
    """
    out, cursor = [], 0
    for wb in word_boundaries:
        word = str(wb.get("word", ""))
        pos = spoken_text.find(word, cursor, cursor + len(word) + _SEARCH_WINDOW) if word else -1
        if pos < 0:
            out.append(wb)
            continue
        start, end = pos, pos + len(word)
        while start > cursor and spoken_text[start - 1] in _LEADING:
            start -= 1
        while end < len(spoken_text) and spoken_text[end] in _TRAILING:
            end += 1
        out.append({**wb, "word": spoken_text[start:end]})
        cursor = end
    return out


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
            except NoAudioReceived:
                if attempt == SYNTHESIS_ATTEMPTS:
                    raise
                delay = RETRY_BASE_DELAY_SECONDS * 2 ** (attempt - 1)
                logger.warning(
                    "Edge-TTS returned no audio (attempt %s/%s), retrying in %.1fs",
                    attempt, SYNTHESIS_ATTEMPTS, delay,
                )
                await asyncio.sleep(delay)

        # Punctuation for the subtitles comes from the same normalised words but
        # without the emphasis commas, which exist only to make the voice pause
        # ("the high-pressure, NEET exam" must not appear on screen).
        display_text = preprocess(text, subject_key, emphasis_words=None)
        word_boundaries = restore_punctuation(word_boundaries, display_text)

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
