import base64
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth.jwt import get_current_seller
from langgraph.errors import GraphRecursionError
from agent.agent import get_agent, clear_thread
from agent.tools import current_seller_id, pending_navigation, pending_data_changed, pop_signals
from services.google_tts import text_to_speech

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str


@router.post("")
async def chat(body: ChatRequest, seller_id: str = Depends(get_current_seller)):
    if not body.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    token = current_seller_id.set(seller_id)
    nav_token = pending_navigation.set("")
    data_token = pending_data_changed.set(False)
    try:
        agent = get_agent()
        config = {"configurable": {"thread_id": seller_id}, "recursion_limit": 25}
        try:
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": body.message}]},
                config=config,
            )
        except GraphRecursionError:
            clear_thread(seller_id)
            result = await agent.ainvoke(
                {"messages": [{"role": "user", "content": body.message}]},
                config=config,
            )
        reply = result["messages"][-1].content
        nav_route, data_changed = pop_signals(seller_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent failed: {str(e)}")
    finally:
        current_seller_id.reset(token)
        pending_navigation.reset(nav_token)
        pending_data_changed.reset(data_token)

    audio_b64 = ""
    try:
        audio_bytes = await text_to_speech(reply)
        audio_b64 = base64.b64encode(audio_bytes).decode()
    except Exception:
        pass

    resp: dict = {"reply": reply, "audio_base64": audio_b64}
    if nav_route:
        resp["navigate"] = nav_route
    if data_changed:
        resp["data_changed"] = True

    return resp
