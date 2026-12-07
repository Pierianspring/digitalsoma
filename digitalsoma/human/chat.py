"""
human/chat.py — let a clinician question a human twin in plain language through an LLM.

The language model sees only READ-ONLY tools. ``ds_update`` (which ingests data) and the
export tools are not offered, and any call outside the allowed set is refused here as well,
so the model cannot change the twin. Expert answers to alert queries are not a tool either.

Works with any client that follows the Anthropic Messages API shape
(``client.messages.create(model=..., system=..., tools=..., messages=...)``).
The API key is read by the client from its own environment; this module never touches it.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from digitalsoma.human.clinician import human_system_prompt
from digitalsoma.soma_agent import SomaDispatcher, TOOL_SCHEMAS

CLINICIAN_TOOL_NAMES = (
    "ds_describe", "ds_get_state", "ds_query_history", "ds_list_solvers", "ds_alarm_status",
    "ds_structural_layer", "ds_risk_status", "ds_risk_trend", "ds_alert_explain",
    "ds_data_gaps", "ds_reference_check",
)


def anthropic_tools(names=CLINICIAN_TOOL_NAMES) -> List[Dict[str, Any]]:
    """The allowed tool schemas converted to the Anthropic tool format."""
    out = []
    for t in TOOL_SCHEMAS:
        f = t["function"]
        if f["name"] in names:
            out.append({"name": f["name"], "description": f["description"], "input_schema": f["parameters"]})
    return out


def ask(client, model: str, ds, question: str, max_turns: int = 8, max_tokens: int = 1024,
        system: Optional[str] = None, history: Optional[List[Dict[str, Any]]] = None,
        extra_context: str = "") -> Dict[str, Any]:
    """
    Ask one question. Returns {"answer": str, "transcript": [...], "messages": [...], "refused_calls": [...]}.

    transcript records every tool call and its result exactly as the model saw it, so an answer
    can be checked against the twin afterwards. Pass the previous result's ``messages`` as
    ``history`` to continue a conversation.
    """
    dispatcher = SomaDispatcher(ds)
    tools = anthropic_tools()
    allowed = set(CLINICIAN_TOOL_NAMES)
    system_text = (system or human_system_prompt()) + (("\n" + extra_context) if extra_context else "")
    messages = list(history or []) + [{"role": "user", "content": question}]
    transcript: List[Dict[str, Any]] = []
    refused: List[str] = []
    answer = ""
    for _ in range(max_turns):
        resp = client.messages.create(model=model, max_tokens=max_tokens, system=system_text, tools=tools, messages=messages)
        blocks = list(resp.content)
        messages.append({"role": "assistant", "content": blocks})
        uses = [b for b in blocks if getattr(b, "type", None) == "tool_use"]
        texts = [b.text for b in blocks if getattr(b, "type", None) == "text"]
        if not uses:
            answer = "\n".join(texts).strip()
            break
        results = []
        for u in uses:
            if u.name in allowed:
                res = dispatcher.dispatch(u.name, dict(u.input or {}))
            else:
                refused.append(u.name)
                res = {"error": f"tool '{u.name}' is not available in this interface"}
            payload = json.dumps(res, default=str)
            transcript.append({"tool": u.name, "input": dict(u.input or {}), "result": res})
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": payload})
        messages.append({"role": "user", "content": results})
    else:
        answer = "(no final answer within the turn limit)"
    return {"answer": answer, "transcript": transcript, "messages": messages, "refused_calls": refused}
