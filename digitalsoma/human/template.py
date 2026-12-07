"""human/template.py — the ``human_adult`` animal-type template and human alarm limits."""
from __future__ import annotations

from typing import Any, Dict

HUMAN_ALARM_THRESHOLDS: Dict[str, Dict[str, Any]] = {
    # Hard-rule bedside alarm limits (orientation values for adult ICU monitoring).
    "core_temp_C":                 {"low": 36.0, "high": 38.3, "label": "hypothermia/fever"},
    "heart_rate_bpm":              {"low": 40.0, "high": 130.0, "label": "bradycardia/tachycardia"},
    "respiratory_rate_bpm":        {"low": 8.0, "high": 28.0, "label": "bradypnoea/tachypnoea"},
    "spo2_pct":                    {"low": 90.0, "high": None, "label": "hypoxaemia"},
    "systolic_bp_mmHg":            {"low": 90.0, "high": 180.0, "label": "hypotension/hypertension"},
    "mean_arterial_pressure_mmHg": {"low": 65.0, "high": None, "label": "low mean arterial pressure"},
    "lactate_mmol_L":              {"low": None, "high": 2.0, "label": "raised lactate"},
}

# Approximate adult reference intervals, for orientation only.
# Laboratory-specific ranges apply; these are not diagnostic limits.
HUMAN_REFERENCE_RANGES: Dict[str, Dict[str, Any]] = {
    "heart_rate_bpm":              {"low": 60, "high": 100, "unit": "/min"},
    "respiratory_rate_bpm":        {"low": 12, "high": 20, "unit": "/min"},
    "core_temp_C":                 {"low": 36.1, "high": 37.8, "unit": "Cel"},
    "spo2_pct":                    {"low": 95, "high": 100, "unit": "%"},
    "systolic_bp_mmHg":            {"low": 90, "high": 140, "unit": "mm[Hg]"},
    "diastolic_bp_mmHg":           {"low": 60, "high": 90, "unit": "mm[Hg]"},
    "mean_arterial_pressure_mmHg": {"low": 70, "high": 105, "unit": "mm[Hg]"},
    "lactate_mmol_L":              {"low": 0.5, "high": 2.0, "unit": "mmol/L"},
    "creatinine_umol_L":           {"low": 45, "high": 110, "unit": "umol/L"},
    "bilirubin_total_umol_L":      {"low": 3, "high": 21, "unit": "umol/L"},
    "platelets_10e9_L":            {"low": 150, "high": 400, "unit": "10*9/L"},
    "wbc_10e9_L":                  {"low": 4, "high": 11, "unit": "10*9/L"},
    "haemoglobin_g_dL":            {"low": 12, "high": 17.5, "unit": "g/dL"},
    "haematocrit_pct":             {"low": 36, "high": 52, "unit": "%"},
    "blood_glucose_mmol_L":        {"low": 3.9, "high": 7.8, "unit": "mmol/L"},
    "potassium_mmol_L":            {"low": 3.5, "high": 5.0, "unit": "mmol/L"},
    "chloride_mmol_L":             {"low": 98, "high": 107, "unit": "mmol/L"},
    "bicarbonate_mmol_L":          {"low": 22, "high": 29, "unit": "mmol/L"},
    "calcium_mmol_L":              {"low": 2.15, "high": 2.55, "unit": "mmol/L"},
    "urea_mmol_L":                 {"low": 2.5, "high": 7.1, "unit": "mmol/L"},
    "phosphate_mg_dL":             {"low": 2.5, "high": 4.5, "unit": "mg/dL"},
    "magnesium_mg_dL":             {"low": 1.7, "high": 2.2, "unit": "mg/dL"},
}

HUMAN_ADULT: Dict[str, Any] = {
    "taxa": "Homo sapiens",
    "ncbi_taxon_id": "9606",
    "body_mass_kg": 70.0,
    "core_temp_normal_C": 37.0,
    "hr_normal_bpm": 75.0,
    "rr_normal_bpm": 16.0,
    "cortisol_normal_nmol_L": 275.0,
    "systems": ["cardiovascular", "respiratory", "renal", "hepatic",
                "haematological", "metabolic", "thermoregulation", "neuroendocrine"],
    "alarm_thresholds": HUMAN_ALARM_THRESHOLDS,
    "replace_default_alarms": True,          # do not inherit the bovine limits
    "reference_ranges": HUMAN_REFERENCE_RANGES,
    "disable_solvers": ["adverse_event_screen"],   # VeDDRA coding is veterinary
    "solver_pack": "human",
}
