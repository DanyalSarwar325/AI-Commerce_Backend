from langgraph.prebuilt import create_react_agent
from langgraph.checkpoint.memory import MemorySaver
from langchain_groq import ChatGroq
from agent.tools import ALL_TOOLS
from agent.prompts import SYSTEM_PROMPT
from config import settings

_agent = None
_checkpointer: MemorySaver | None = None


def _build_agent() -> object:
    global _checkpointer
    model = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=settings.groq_api_key,
        temperature=0,
    )
    _checkpointer = MemorySaver()
    return create_react_agent(
        model,
        tools=ALL_TOOLS,
        prompt=SYSTEM_PROMPT,
        checkpointer=_checkpointer,
    )


def init_agent():
    global _agent
    try:
        _agent = _build_agent()
        print("LangGraph agent initialised.")
    except Exception as e:
        print(f"WARNING: LangGraph agent failed to initialise: {e}")
        print("Voice commands will be unavailable. All other features work normally.")


def reset_agent():
    """Re-create the agent with a fresh checkpointer, clearing all conversation history."""
    global _agent
    try:
        _agent = _build_agent()
        print("LangGraph agent reset with fresh state.")
    except Exception as e:
        print(f"WARNING: Agent reset failed: {e}")


def clear_thread(thread_id: str):
    """Delete a single thread's history so the next call starts fresh."""
    if _checkpointer and hasattr(_checkpointer, "storage"):
        keys_to_del = [k for k in _checkpointer.storage if k[0] == thread_id]
        for k in keys_to_del:
            del _checkpointer.storage[k]


def get_agent():
    if _agent is None:
        raise RuntimeError("Voice agent is not available. Check your GROQ_API_KEY and LangChain setup.")
    return _agent
