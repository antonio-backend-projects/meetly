# agents.py
import os
import re
from typing import Optional, TypedDict
from dotenv import load_dotenv

from langgraph.graph import StateGraph, END
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI

from db import load_state
from rag import rag_answer  # RAG ibrido (concise) definito in rag.py

load_dotenv()

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# LLM LangChain-native (niente client OpenAI diretto)
llm_cls = ChatOpenAI(model=MODEL, temperature=0.0)  # max_tokens si passa a livello di invoke se serve

class RouterState(TypedDict):
    user_id: str
    message: str
    intent: Optional[str]
    response: Optional[str]

# --- Heuristic fast-path: evita chiamata LLM quando è ovvio che sia "booking"
BOOKING_HINTS = (
    "prenot", "appunt", "booking", "incontra", "meeting", "meet", "calend"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
DATE_RE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
TIME_RE = re.compile(r"\b\d{1,2}[:\.]\d{2}\b")

def _obvious_booking(text: str) -> bool:
    t = text.lower()
    if any(k in t for k in BOOKING_HINTS):
        return True
    if EMAIL_RE.search(t) or DATE_RE_ISO.search(t) or TIME_RE.search(t):
        return True
    return False

def classify_intent(message: str) -> str:
    """
    1) Euristica veloce -> 'booking' se palese
    2) Altrimenti LLM (LangChain) -> 'booking' | 'support'
    """
    if _obvious_booking(message):
        return "booking"

    msgs = [
        SystemMessage(content="Classifica il messaggio come 'booking' o 'support'. Rispondi SOLO con una parola."),
        HumanMessage(content=message),
    ]
    out = llm_cls.invoke(msgs)  # AIMessage
    label = (out.content or "").strip().lower()
    return "booking" if ("book" in label or "prenot" in label or "appunt" in label) else "support"

def router_node(state: RouterState) -> RouterState:
    state["intent"] = classify_intent(state["message"])
    return state

def support_node(state: RouterState) -> RouterState:
    """
    Passa al RAG la domanda corrente + un breve contesto (ultimi scambi)
    per abilitare follow-up intelligenti.
    """
    hist = load_state(state["user_id"]) or {}
    last_msgs = hist.get("messages", [])[-4:]  # contesto breve
    prior = "\n".join(
        f"{m.get('role')}: {m.get('content')}"
        for m in last_msgs
        if isinstance(m, dict) and m.get("content")
    )
    q = state["message"] if not prior else f"(Contesto precedente: {prior})\n\nDomanda attuale: {state['message']}"
    state["response"] = rag_answer(q)
    return state

# --- LangGraph
graph = StateGraph(RouterState)
graph.add_node("router", router_node)
graph.add_node("support", support_node)
graph.set_entry_point("router")
graph.add_conditional_edges("router", lambda s: s["intent"], {
    "support": "support",
    "booking": END
})
graph.add_edge("support", END)
support_orchestrator = graph.compile()

def run_support_agent(user_id: str, message: str) -> Optional[str]:
    """
    Esegue l'orchestratore di supporto.
    Ritorna None se il messaggio è di tipo 'booking' (così il tuo flusso booking gestisce il resto).
    """
    out = support_orchestrator.invoke(
        {"user_id": user_id, "message": message, "intent": None, "response": None},
        config=RunnableConfig()
    )
    if out.get("intent") == "support":
        return out.get("response")
    return None
