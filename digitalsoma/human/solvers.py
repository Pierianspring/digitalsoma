"""
human/solvers.py — bedside-rule calculators for human twins.

Each solver has the signature fn(params, state) -> dict and is registered as
part of the "human" solver pack by ``build_soma()`` for ``human_adult`` twins.
Missing measurements count as "criterion not met" (as in the study features);
the ``*_n_measured`` outputs say how many inputs were actually available.
"""
from __future__ import annotations

from typing import Any, Dict, List

# Organ-dysfunction cut-offs expressed in canonical units
CREATININE_FLAG_UMOL_L = 176.8      # 2.0 mg/dL
BILIRUBIN_FLAG_UMOL_L = 34.2        # 2.0 mg/dL
LACTATE_FLAG_MMOL_L = 2.0
PLATELET_FLAG = 100.0
MAP_FLAG = 65.0
SPO2_FLAG = 92.0


def _num(state: Dict[str, Any], key: str):
    v = state.get(key)
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def solver_sirs(params: Dict, state: Dict) -> Dict:
    t, hr, rr, wbc = (_num(state, k) for k in ("core_temp_C", "heart_rate_bpm", "respiratory_rate_bpm", "wbc_10e9_L"))
    flags = {
        "sirs_temp": t is not None and (t > 38.0 or t < 36.0),
        "sirs_hr": hr is not None and hr > 90.0,
        "sirs_resp": rr is not None and rr > 20.0,
        "sirs_wbc": wbc is not None and (wbc > 12.0 or wbc < 4.0),
    }
    out: Dict[str, Any] = {k: int(v) for k, v in flags.items()}
    out["sirs_count"] = int(sum(flags.values()))
    out["sirs_n_measured"] = sum(x is not None for x in (t, hr, rr, wbc))
    return out


def solver_qsofa(params: Dict, state: Dict) -> Dict:
    rr, sbp = _num(state, "respiratory_rate_bpm"), _num(state, "systolic_bp_mmHg")
    a, b = int(rr is not None and rr >= 22.0), int(sbp is not None and sbp <= 100.0)
    return {"qsofa_resp": a, "qsofa_sbp": b, "qsofa_count": a + b,
            "qsofa_note": "altered mentation is not measured, so the score has a maximum of 2"}


def solver_shock_index(params: Dict, state: Dict) -> Dict:
    hr, sbp = _num(state, "heart_rate_bpm"), _num(state, "systolic_bp_mmHg")
    if hr is None or sbp is None or sbp <= 0:
        return {}
    return {"shock_index": hr / sbp}


def solver_organ_flags(params: Dict, state: Dict) -> Dict:
    checks = [
        ("low_map", "mean_arterial_pressure_mmHg", lambda v: v < MAP_FLAG),
        ("low_spo2", "spo2_pct", lambda v: v < SPO2_FLAG),
        ("raised_lactate", "lactate_mmol_L", lambda v: v > LACTATE_FLAG_MMOL_L),
        ("raised_creatinine", "creatinine_umol_L", lambda v: v > CREATININE_FLAG_UMOL_L),
        ("raised_bilirubin", "bilirubin_total_umol_L", lambda v: v > BILIRUBIN_FLAG_UMOL_L),
        ("low_platelets", "platelets_10e9_L", lambda v: v < PLATELET_FLAG),
    ]
    names: List[str] = []
    for label, key, test in checks:
        v = _num(state, key)
        if v is not None and test(v):
            names.append(label)
    return {"organ_flag_count": len(names), "organ_flag_names": names}


HUMAN_SUMMARY_KEYS = [
    "heart_rate_bpm", "respiratory_rate_bpm", "core_temp_C", "spo2_pct",
    "systolic_bp_mmHg", "mean_arterial_pressure_mmHg", "lactate_mmol_L",
    "sirs_count", "qsofa_count", "shock_index", "organ_flag_count",
    "sepsis_risk_evidence", "sepsis_alert_state",
]


def human_solver_pack(ds) -> None:
    """Register the human bedside-rule calculators on *ds*."""
    ds.register_method("human_sirs", solver_sirs, summary_keys=["sirs_count"])
    ds.register_method("human_qsofa", solver_qsofa, summary_keys=["qsofa_count"])
    ds.register_method("human_shock_index", solver_shock_index, summary_keys=["shock_index"])
    ds.register_method("human_organ_flags", solver_organ_flags, summary_keys=["organ_flag_count"])
    ds.register_summary_keys(HUMAN_SUMMARY_KEYS, replace_defaults=True)
