import asyncio
import logging
from groq import Groq
from config import settings

logger = logging.getLogger(__name__)

_SYSTEM = (
    "You are a transliterator. Convert the given Hindi/Urdu text into Roman Urdu "
    "(Latin script as spoken in Pakistan). Keep English words, numbers, and brand "
    "names exactly as-is. Output ONLY the transliterated text, nothing else."
)

_client: Groq | None = None


def _get_client() -> Groq:
    global _client
    if _client is None:
        _client = Groq(api_key=settings.groq_api_key)
    return _client


def _is_latin(text: str) -> bool:
    """Return True if the text is already predominantly Latin script."""
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    total = sum(1 for c in text if c.isalpha())
    return total == 0 or (latin / total) > 0.6


def _transliterate_sync(text: str) -> str:
    if _is_latin(text):
        return text
    if not settings.groq_api_key:
        return text
    try:
        resp = _get_client().chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": text},
            ],
            temperature=0,
            max_tokens=256,
        )
        return (resp.choices[0].message.content or text).strip()
    except Exception:
        # Fallback to original transcript if transliteration service is unavailable.
        logger.warning("Transliteration failed; using original transcript.", exc_info=True)
        return text


async def to_roman_urdu(text: str) -> str:
    """Convert Hindi/Devanagari/Urdu-script text to Roman Urdu. Passes through text that is already Latin."""
    return await asyncio.to_thread(_transliterate_sync, text)
