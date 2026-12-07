"""
human/clinician.py — read-only question helpers for a clinician talking to a human twin
through the language-model tools (see soma_agent.py).

Every function returns plain, JSON-serialisable dicts that say explicitly when data is
missing, so the language model has nothing to guess. None of these functions change the twin.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from digitalsoma.ontology.vocab import canonical_key

STATE_MEANING = {
    "quiet": "evidence is at or below the alert threshold; no alert",
    "alert": "alert is on: evidence is high, or the expert confirmed sepsis for this patient",
    "query_pending": "evidence is in the uncertain band and the expert has not yet answered",
    "silenced": "the expert said not septic; alert is held off for up to 6 hours unless the evidence rises clearly",
    "not_scored": "the model has not scored this hour yet",
}
NOTE = "Decision support only: this flags a patient for clinician review and is not a diagnosis."

VITALS = ["heart_rate_bpm", "spo2_pct", "core_temp_C", "systolic_bp_mmHg", "mean_arterial_pressure_mmHg", "respiratory_rate_bpm"]
LABS = ["lactate_mmol_L", "creatinine_umol_L", "bilirubin_total_umol_L", "platelets_10e9_L", "wbc_10e9_L",
        "haemoglobin_g_dL", "haematocrit_pct", "blood_glucose_mmol_L", "potassium_mmol_L", "chloride_mmol_L",
        "bicarbonate_mmol_L", "calcium_mmol_L", "urea_mmol_L", "phosphate_mg_dL", "magnesium_mg_dL"]


def _sepsis(ds):
    s = getattr(ds, "sepsis", None)
    return s


def _now(ds) -> Optional[float]:
    tsl = ds._dl._tsl
    return tsl[-1]["timestamp"] if tsl else None


def risk_status(ds) -> Dict[str, Any]:
    s = _sepsis(ds)
    if s is None:
        return {"available": False, "reason": "no sepsis model is attached to this twin", "note": NOTE}
    rec = s.hist[-1] if s.hist else None
    if rec is None:
        return {"available": False, "reason": "no data has been ingested yet", "note": NOTE}
    out: Dict[str, Any] = {"available": bool(rec["scored"]), "latest_icu_hour_index": rec["row"],
                           "hours_of_data": len(s.hist), "threshold": s.model.t,
                           "upper_band_edge": s.model.thi, "expert_queries_so_far": s.expert.n_queries, "note": NOTE}
    if rec["scored"]:
        state = rec["state"]
        out.update(risk_score=rec["score"], evidence=rec["evidence"], alert_state=state,
                   alert_state_meaning=STATE_MEANING.get(state, state),
                   expert_query_pending=state == "query_pending")
    else:
        out.update(reason=rec.get("reason", "not scored"), alert_state="not_scored",
                   alert_state_meaning=STATE_MEANING["not_scored"])
    return out


def risk_trend(ds, hours: int = 12) -> Dict[str, Any]:
    s = _sepsis(ds)
    if s is None:
        return {"available": False, "reason": "no sepsis model is attached to this twin", "note": NOTE}
    recs = [r for r in s.hist if r["scored"]][-max(1, int(hours)):]
    if not recs:
        return {"available": False, "reason": "no hour has been scored yet", "note": NOTE}
    band = max(s.model.thi - s.model.t, 1e-9)
    change = recs[-1]["evidence"] - recs[0]["evidence"]
    direction = "rising" if change > 0.1 * band else "falling" if change < -0.1 * band else "roughly flat"
    return {"available": True, "hours_returned": len(recs), "direction": direction, "evidence_change": change,
            "points": [{"icu_hour_index": r["row"], "evidence": r["evidence"], "score": r["score"], "alert_state": r["state"]} for r in recs],
            "threshold": s.model.t, "upper_band_edge": s.model.thi, "note": NOTE}


def alert_explain(ds, top_k: int = 6) -> Dict[str, Any]:
    s = _sepsis(ds)
    if s is None:
        return {"available": False, "reason": "no sepsis model is attached to this twin", "note": NOTE}
    top = s.explain(int(top_k))
    if not top:
        return {"available": False, "reason": "no hour has been scored yet", "note": NOTE}
    snap = ds._dl.snapshot()
    rules = {k: snap.get(k) for k in ("sirs_count", "qsofa_count", "organ_flag_count", "organ_flag_names", "shock_index")}
    return {"available": True, "alert_state": s.hist[-1].get("state"),
            "most_unusual_features": [{"feature": t["label"], "value": t["value"], **({"unit": t["unit"]} if "unit" in t else {}),
                                      "z_vs_training_patients": round(t["z"], 2)} for t in top],
            "bedside_rules_now": rules,
            "how_to_read": ("z shows how many standard deviations the measure is from the average of the training patients; "
                            "it describes how unusual the measurements are, not what caused the alert"),
            "note": NOTE}


def data_gaps(ds) -> Dict[str, Any]:
    now = _now(ds)
    if now is None:
        return {"available": False, "reason": "no data has been ingested yet"}
    last = ds._dl.last_observed()
    def age(k):
        return None if k not in last else round((now - last[k]) / 3600.0, 1)
    vit = {k: age(k) for k in VITALS}
    lab = {k: age(k) for k in LABS}
    return {"available": True,
            "hours_since_last_measured_vitals": vit, "hours_since_last_measured_labs": lab,
            "vitals_never_measured": [k for k, v in vit.items() if v is None],
            "labs_never_measured": [k for k, v in lab.items() if v is None],
            "vitals_older_than_6h": [k for k, v in vit.items() if v is not None and v > 6],
            "labs_older_than_24h": [k for k, v in lab.items() if v is not None and v > 24]}


def reference_check(ds, property: str) -> Dict[str, Any]:
    ck = canonical_key(property)
    value = ds._dl.get(ck)
    ref = ds.reference_ranges.get(ck)
    out: Dict[str, Any] = {"property": property, "canonical_key": ck, "value": value, "found": value is not None}
    if ref is None:
        out["reference_range"] = None
        out["status"] = "no reference range is stored for this property"
        return out
    out["reference_range"] = ref
    if value is None:
        out["status"] = "no value measured"
        return out
    out["status"] = "below range" if value < ref["low"] else "above range" if value > ref["high"] else "within range"
    now, last = _now(ds), ds._dl.last_observed().get(ck)
    if now is not None and last is not None:
        out["hours_since_measured"] = round((now - last) / 3600.0, 1)
    out["caveat"] = "approximate adult reference interval for orientation; laboratory-specific ranges apply"
    return out


HUMAN_SYSTEM_PROMPT = """You help a clinician question the digital twin of one adult ICU patient. \
You can only read from the twin, through the tools you are given.

Rules:
1. Every number you state must come from a tool result in this conversation. Give the unit and, where known, the ICU hour.
2. If a tool says data is missing, stale or not scored, say so plainly. Never estimate or fill a gap.
3. You support the clinician's decision. Do not diagnose, prescribe or tell staff what to do, and do not express certainty about sepsis.
4. You cannot answer the expert's alert queries, silence or confirm an alert, or change any data.
5. Describe model outputs as how unusual the measurements are compared with the training patients, not as causes.
6. If a question cannot be answered from the twin's data, say that. Keep answers short and in plain language.
"""

SOMA_LLM_CONTEXT_HUMAN: Dict[str, Any] = {
    "framework": "DigitalSoma",
    "twin_type": "human_adult (ICU)",
    "purpose": "decision support for sepsis: read-only questioning of one patient's digital twin",
    "example_queries": [
        "How is this patient now, and is the sepsis alert on?",
        "Is the risk rising over the last 12 hours?",
        "Why is the patient flagged? Which measurements stand out?",
        "Which measurements are old or missing?",
        "Is the lactate within the reference range, and when was it measured?",
    ],
    "system_prompt": HUMAN_SYSTEM_PROMPT,
}


def human_system_prompt() -> str:
    """System prompt to give the language model together with the twin tools."""
    return HUMAN_SYSTEM_PROMPT
