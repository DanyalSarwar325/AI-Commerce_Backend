import asyncio
import io
from gtts import gTTS


def _tts_sync(text: str, lang: str = "ur") -> bytes:
    tts = gTTS(text=text, lang=lang)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    return buf.getvalue()


async def text_to_speech(text: str, lang: str = "ur") -> bytes:
    """Generate MP3 audio from text using Google Translate TTS (free, no API key)."""
    return await asyncio.to_thread(_tts_sync, text, lang)
