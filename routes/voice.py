import base64
import logging
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse

from auth.jwt import get_current_seller
from services.assemblyai_stt import transcribe_audio
from services.transliterate import to_roman_urdu
from services.google_tts import text_to_speech
from langgraph.errors import GraphRecursionError
from agent.agent import get_agent, clear_thread
from agent.tools import current_seller_id, pending_navigation, pending_data_changed, pop_signals

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/voice-command", tags=["voice"])


def _is_groq_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        exc.__class__.__name__ == "AuthenticationError"
        or "invalid api key" in msg
        or "invalid_api_key" in msg
        or "authentication" in msg and "groq" in msg
    )


@router.post("")
async def voice_command(
    audio: UploadFile = File(...),
    seller_id: str = Depends(get_current_seller),
):
    try:
        transcript = await transcribe_audio(audio)
    except Exception as e:
        logger.exception("STT failed")
        raise HTTPException(status_code=500, detail=f"STT failed: {str(e)}")

    if not transcript or not transcript.strip():
        raise HTTPException(status_code=400, detail="Could not transcribe audio. Please speak clearly.")

    try:
        transcript = await to_roman_urdu(transcript)
    except Exception:
        logger.warning("Transliteration step failed; continuing with original transcript.", exc_info=True)

    token = current_seller_id.set(seller_id)
    nav_token = pending_navigation.set("")
    data_token = pending_data_changed.set(False)
    try:
        agent = get_agent()
        config = {"configurable": {"thread_id": seller_id}, "recursion_limit": 25}
        try:
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": transcript}]},
                config=config,
            )
        except GraphRecursionError:
            logger.warning("Recursion limit hit for %s — clearing thread and retrying", seller_id)
            clear_thread(seller_id)
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": transcript}]},
                config=config,
            )
        reply_text = result["messages"][-1].content
        nav_route, data_changed = pop_signals(seller_id)
    except Exception as e:
        logger.exception("Agent failed")
        if _is_groq_auth_error(e):
            raise HTTPException(
                status_code=503,
                detail="Voice AI is not configured correctly. Please set a valid GROQ_API_KEY in .env and restart backend.",
            )
        raise HTTPException(status_code=500, detail="Voice assistant failed. Please try again.")
    finally:
        current_seller_id.reset(token)
        pending_navigation.reset(nav_token)
        pending_data_changed.reset(data_token)

    audio_b64 = ""
    try:
        audio_bytes = await text_to_speech(reply_text)
        audio_b64 = base64.b64encode(audio_bytes).decode()
    except Exception:
        pass

    resp: dict = {
        "transcript": transcript,
        "reply": reply_text,
        "audio_base64": audio_b64,
    }
    if nav_route:
        resp["navigate"] = nav_route
    if data_changed:
        resp["data_changed"] = True

    return JSONResponse(resp)
