"""
human/vocabulary.py — human clinical (ICU) vocabulary for DigitalSoma.

Registers canonical properties for the variables of the PhysioNet/CinC 2019
sepsis challenge that the core vocabulary does not already cover, and provides
a unit-converting mapper from PhysioNet records to canonical readings.

Canonical units are SI/UCUM wherever the core vocabulary already uses them
(for example creatinine in umol/L, glucose in mmol/L). Values coming from a
source that uses other units (PhysioNet uses mg/dL for several labs) must go
through ``physionet_to_readings`` so that a value is never stored in the wrong unit.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from digitalsoma.ontology.vocab import OntologyProperty, register_property, canonical_key

_SNOMED = "http://snomed.info/id/"

# canonical properties added for humans (core ones are reused where they exist)
_NEW: Tuple[OntologyProperty, ...] = (
    OntologyProperty("lactate_mmol_L", _SNOMED + "83036002", "mmol/L", ["Lactate", "lactate", "lactic_acid"], "Blood lactate concentration"),
    OntologyProperty("bilirubin_total_umol_L", _SNOMED + "359986008", "umol/L", ["Bilirubin_total", "bilirubin", "total_bilirubin"], "Total bilirubin"),
    OntologyProperty("platelets_10e9_L", _SNOMED + "61928009", "10*9/L", ["Platelets", "platelets", "PLT", "plt"], "Platelet count"),
    OntologyProperty("bicarbonate_mmol_L", _SNOMED + "88645005", "mmol/L", ["HCO3", "bicarbonate"], "Serum bicarbonate"),
    OntologyProperty("urea_mmol_L", _SNOMED + "273967009", "mmol/L", ["BUN", "bun", "urea"], "Blood urea (from BUN)"),
    OntologyProperty("calcium_mmol_L", _SNOMED + "71878006", "mmol/L", ["Calcium", "calcium"], "Serum calcium"),
    OntologyProperty("chloride_mmol_L", _SNOMED + "46511006", "mmol/L", ["Chloride", "chloride"], "Serum chloride"),
    OntologyProperty("potassium_mmol_L", _SNOMED + "59573005", "mmol/L", ["Potassium", "potassium"], "Serum potassium"),
    OntologyProperty("magnesium_mg_dL", _SNOMED + "79717001", "mg/dL", ["Magnesium", "magnesium"], "Serum magnesium (mg/dL; PhysioNet labels it mmol/dL but values are mg/dL)"),
    OntologyProperty("phosphate_mg_dL", _SNOMED + "104866001", "mg/dL", ["Phosphate", "phosphate"], "Serum phosphate"),
    OntologyProperty("etco2_mmHg", _SNOMED + "250774007", "mm[Hg]", ["EtCO2", "etco2"], "End-tidal carbon dioxide"),
    OntologyProperty("icu_los_h", _SNOMED + "305351004", "h", ["ICULOS", "icu_los", "icu_hours"], "Hours since ICU admission"),
)

_REGISTERED = False


def register_human_vocabulary() -> None:
    """Register the human canonical properties once (idempotent)."""
    global _REGISTERED
    if _REGISTERED:
        return
    for p in _NEW:
        register_property(p)
    _REGISTERED = True


# PhysioNet column -> (canonical key, factor to convert PhysioNet value to canonical unit)
# canonical = physionet * factor ; physionet = canonical / factor
PHYSIONET_MAP: Dict[str, Tuple[str, float]] = {
    "HR": ("heart_rate_bpm", 1.0),
    "O2Sat": ("spo2_pct", 1.0),
    "Temp": ("core_temp_C", 1.0),
    "SBP": ("systolic_bp_mmHg", 1.0),
    "MAP": ("mean_arterial_pressure_mmHg", 1.0),
    "DBP": ("diastolic_bp_mmHg", 1.0),
    "Resp": ("respiratory_rate_bpm", 1.0),
    "EtCO2": ("etco2_mmHg", 1.0),
    "HCO3": ("bicarbonate_mmol_L", 1.0),
    "BUN": ("urea_mmol_L", 0.357),           # BUN mg/dL -> urea mmol/L
    "Calcium": ("calcium_mmol_L", 0.2495),   # mg/dL -> mmol/L
    "Chloride": ("chloride_mmol_L", 1.0),
    "Creatinine": ("creatinine_umol_L", 88.4),
    "Glucose": ("blood_glucose_mmol_L", 0.0555),
    # PhysioNet documents lactate as mg/dL, but the recorded values behave as mmol/L
    # (set A median 1.5, 95th percentile 4.2), so they are used unchanged.
    "Lactate": ("lactate_mmol_L", 1.0),
    "Magnesium": ("magnesium_mg_dL", 1.0),
    "Phosphate": ("phosphate_mg_dL", 1.0),
    "Potassium": ("potassium_mmol_L", 1.0),
    "Bilirubin_total": ("bilirubin_total_umol_L", 17.104),
    "Hct": ("haematocrit_pct", 1.0),
    "Hgb": ("haemoglobin_g_dL", 1.0),
    "WBC": ("wbc_10e9_L", 1.0),
    "Platelets": ("platelets_10e9_L", 1.0),
    "ICULOS": ("icu_los_h", 1.0),
}
CANONICAL_TO_PHYSIONET: Dict[str, Tuple[str, float]] = {v[0]: (k, v[1]) for k, v in PHYSIONET_MAP.items()}


def _isnan(x: Any) -> bool:
    try:
        return x != x
    except Exception:  # noqa: BLE001
        return False


def physionet_to_readings(row: Dict[str, Any]) -> Dict[str, float]:
    """
    Convert one PhysioNet hourly record (dict of column -> value, NaN or None
    for not measured) to canonical readings in canonical units. Unmeasured
    columns are omitted, so only real measurements are ingested.
    """
    out: Dict[str, float] = {}
    for col, (key, factor) in PHYSIONET_MAP.items():
        v = row.get(col)
        if v is None or _isnan(v):
            continue
        out[key] = float(v) * factor
    return out


def canonical_to_physionet_value(key: str, value: float) -> Optional[Tuple[str, float]]:
    """Inverse of the mapper for one value: returns (PhysioNet column, value in PhysioNet units)."""
    ck = canonical_key(key)
    if ck not in CANONICAL_TO_PHYSIONET:
        return None
    col, factor = CANONICAL_TO_PHYSIONET[ck]
    return col, float(value) / factor
