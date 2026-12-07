"""
human/risk.py — sepsis risk model plug-in and expert-in-the-loop alerting.

A fitted kernel-SVM risk model is loaded from a ``.npz`` artifact and registered
as one of the twin's own solvers. Every ``update_sync()`` the twin
  1. rebuilds the model's features from its own observation history,
  2. scores the hour (risk score),
  3. averages the last three scored hours (evidence), and
  4. passes the evidence through the alert logic: a plain threshold, or a threshold
     with an expert in the loop (the expert is asked about uncertain hours).

The alerting is decision support only: it flags a patient for a clinician to review.
Expert answers are given through ``twin.sepsis.expert.answer(...)`` in Python; they
are deliberately NOT exposed as a language-model tool.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional

try:
    import numpy as np
except ImportError as exc:  # pragma: no cover
    raise ImportError("digitalsoma.human.risk needs numpy: pip install numpy") from exc

from digitalsoma.human.features import ALLV, compute_features, feature_names
from digitalsoma.human.vocabulary import CANONICAL_TO_PHYSIONET

MIN_ROW = 6          # first scored ICU hour (0-based row index)

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

class SepsisRiskModel:
    """RBF-kernel SVM decision function with its preprocessing and alert settings."""

    def __init__(self, sv, w, b, gamma, med, lo, hi, mu, sd, t, thi,
                 names: Optional[List[str]] = None, delta_frac: float = 0.5,
                 tmax: int = 6, evidence_k: int = 3, info: Optional[Dict[str, Any]] = None) -> None:
        self.sv, self.w, self.b, self.gamma = np.asarray(sv, float), np.asarray(w, float), float(b), float(gamma)
        self.med, self.lo, self.hi = np.asarray(med, float), np.asarray(lo, float), np.asarray(hi, float)
        self.mu, self.sd = np.asarray(mu, float), np.asarray(sd, float)
        self.t, self.thi = float(t), float(thi)
        self.names = list(names) if names is not None else feature_names()
        self.delta_frac, self.tmax, self.evidence_k = float(delta_frac), int(tmax), int(evidence_k)
        self.info = dict(info or {})
        if self.sv.shape[1] != len(self.names):
            raise ValueError("support vectors and feature names disagree in length")

    def standardise(self, X):
        X = np.asarray(X, float)
        return (np.clip(np.where(np.isnan(X), self.med, X), self.lo, self.hi) - self.mu) / self.sd

    def decision(self, X) -> "np.ndarray":
        Z = np.atleast_2d(self.standardise(X))
        d2 = (Z ** 2).sum(1)[:, None] + (self.sv ** 2).sum(1)[None, :] - 2.0 * Z @ self.sv.T
        return np.exp(-self.gamma * np.maximum(d2, 0.0)) @ self.w + self.b

    def save(self, path: str) -> None:
        np.savez(path, sv=self.sv, w=self.w, b=self.b, gamma=self.gamma, med=self.med, lo=self.lo, hi=self.hi,
                 mu=self.mu, sd=self.sd, t=self.t, thi=self.thi, names=np.array(self.names),
                 delta_frac=self.delta_frac, tmax=self.tmax, evidence_k=self.evidence_k,
                 info=np.array(repr(self.info)))

    @classmethod
    def load(cls, path: str) -> "SepsisRiskModel":
        z = np.load(path, allow_pickle=False)
        return cls(z["sv"], z["w"], z["b"], z["gamma"], z["med"], z["lo"], z["hi"], z["mu"], z["sd"], z["t"], z["thi"],
                   names=[str(x) for x in z["names"]], delta_frac=float(z["delta_frac"]),
                   tmax=int(z["tmax"]), evidence_k=int(z["evidence_k"]), info={"source": str(z["info"])})


def calibrate_thresholds(evidence, label, patient_id, recall: float, band_quantile: float = 0.75):
    """
    Choose the alert threshold t so that a share ``recall`` of septic patients reach it
    (patient maximum evidence over label-1 hours), and the upper band edge thi as the
    ``band_quantile`` of non-septic hours above t. Use validation patients only.
    """
    evidence, label, patient_id = np.asarray(evidence), np.asarray(label), np.asarray(patient_id)
    peaks = {}
    for e, l, p in zip(evidence, label, patient_id):
        if l == 1:
            peaks[p] = max(peaks.get(p, -np.inf), e)
    t = float(np.quantile(list(peaks.values()), 1.0 - recall))
    above = evidence[(label == 0) & (evidence > t)]
    # with no non-septic hour above t the band has nothing to be uncertain about: use the largest evidence seen
    thi = float(np.quantile(above, band_quantile)) if above.size else float(max(evidence.max(), t))
    return t, thi


# ---------------------------------------------------------------------------
# Alert logic
# ---------------------------------------------------------------------------

class ExpertLoop:
    """
    Alert state machine for one patient.

    states: "quiet"          evidence at or below the threshold
            "alert"          evidence at or above the upper band edge, or the expert confirmed sepsis
            "query_pending"  evidence is inside the uncertain band; the expert has not answered yet
            "silenced"       expert said not septic: no alert for up to ``tmax`` hours unless the evidence
                             rises clearly (by ``delta_frac`` of the band width) above the answered level

    If ``oracle`` (a callable returning True when the patient is septic) is given, queries are answered
    immediately; this is how the study simulated a perfect expert. Without it, call ``answer()``.
    With ``use_expert=False`` the logic is a plain threshold (no expert).
    """

    def __init__(self, t: float, thi: float, delta_frac: float = 0.5, tmax: int = 6,
                 oracle: Optional[Callable[[], bool]] = None, use_expert: bool = True) -> None:
        self.t, self.thi, self.delta, self.tmax = t, thi, delta_frac * (thi - t), tmax
        self.oracle, self.use_expert = oracle, use_expert
        self.confirmed = False
        self.level: Optional[float] = None
        self.level_at = -10 ** 9
        self.i = -1
        self.pending: Optional[Dict[str, Any]] = None
        self.n_queries = 0
        self.log: List[Dict[str, Any]] = []

    def step(self, u: float) -> str:
        self.i += 1
        state = self._decide(u)
        self.log.append({"i": self.i, "evidence": u, "state": state})
        return state

    def _decide(self, u: float) -> str:
        if not self.use_expert:
            return "alert" if u > self.t else "quiet"
        if self.confirmed:
            return "alert"
        if self.pending is not None:
            return "query_pending"
        if u <= self.t:
            return "quiet"
        if self.level is not None and self.i - self.level_at < self.tmax and u <= self.level + self.delta:
            return "silenced"
        if u < self.thi:
            self.n_queries += 1
            self.pending = {"i": self.i, "evidence": u}
            if self.oracle is not None:
                return self.answer(bool(self.oracle()))
            return "query_pending"
        return "alert"

    def answer(self, is_septic: bool) -> str:
        """Record the expert's answer to the pending query. Returns the resulting state."""
        if self.pending is None:
            raise RuntimeError("no expert query is pending")
        p, self.pending = self.pending, None
        if is_septic:
            self.confirmed = True
            return "alert"
        self.level, self.level_at = p["evidence"], p["i"]
        return "silenced"


# ---------------------------------------------------------------------------
# Solver
# ---------------------------------------------------------------------------

RISK_SUMMARY_KEYS = ["sepsis_risk_score", "sepsis_risk_evidence", "sepsis_alert_state"]


class SepsisRiskSolver:
    """
    Callable solver ``fn(params, state)`` plus the patient's scoring history.
    Attribute ``expert`` is the ExpertLoop for this patient.
    """

    def __init__(self, ds, model: SepsisRiskModel, use_expert: bool = True,
                 oracle: Optional[Callable[[], bool]] = None) -> None:
        self.ds, self.model = ds, model
        self.expert = ExpertLoop(model.t, model.thi, model.delta_frac, model.tmax, oracle=oracle, use_expert=use_expert)
        self.raw: List["np.ndarray"] = []          # one row per update, PhysioNet units, NaN = not measured
        self.hist: List[Dict[str, Any]] = []       # one record per update
        self.scores: List[float] = []
        self.last_features: Optional["np.ndarray"] = None

    # -- helpers -------------------------------------------------------------
    def _admission(self) -> "np.ndarray":
        md = self.ds.metadata
        g = lambda k: float(md[k]) if md.get(k) is not None else float("nan")
        return np.array([float("nan"), g("age_years"), g("hosp_adm_time_h"), g("gender"), g("unit1"), g("unit2")])

    def __call__(self, params: Dict, state: Dict) -> Dict:
        ctx = self.ds._ctx
        row = np.full(len(ALLV) + 1, np.nan)             # 21 variables + ICULOS
        for key, v in ctx["readings"].items():
            hit = CANONICAL_TO_PHYSIONET.get(key)
            if hit is None or hit[0] not in ALLV + ["ICULOS"]:
                continue
            col, factor = hit
            idx = len(ALLV) if col == "ICULOS" else ALLV.index(col)
            row[idx] = float(v) / factor
        self.raw.append(row)
        raw = np.vstack(self.raw)
        adm = np.tile(self._admission(), (len(raw), 1))
        adm[:, 0] = raw[:, len(ALLV)]
        X, keep = compute_features(raw[:, :len(ALLV)], adm)
        n = len(raw) - 1                                   # 0-based row index of this hour
        rec: Dict[str, Any] = {"row": n, "timestamp": ctx["timestamp"], "scored": False}
        out: Dict[str, Any] = {}
        if n < MIN_ROW:
            out["sepsis_alert_state"] = "not_scored"
            rec["reason"] = f"fewer than {MIN_ROW + 1} hours of data"
        elif not keep[-1]:
            out["sepsis_alert_state"] = "not_scored"
            rec["reason"] = "not all six vital signs have been measured yet"
        else:
            self.last_features = X[-1]
            score = float(self.model.decision(X[-1])[0])
            self.scores.append(score)
            k = self.model.evidence_k
            u = float(np.mean(self.scores[-k:]))
            st = self.expert.step(u)
            out.update({"sepsis_risk_score": score, "sepsis_risk_evidence": u, "sepsis_alert_state": st,
                        "sepsis_alert": st == "alert", "sepsis_query_pending": st == "query_pending"})
            rec.update(scored=True, score=score, evidence=u, state=st)
        self.hist.append(rec)
        out["sepsis_threshold"] = self.model.t
        out["sepsis_upper_band_edge"] = self.model.thi
        return out

    # -- clinician-facing summaries ------------------------------------------
    def answer(self, is_septic: bool) -> str:
        """Expert answer to the pending query; updates the latest history record."""
        st = self.expert.answer(is_septic)
        if self.hist:
            self.hist[-1]["state"] = st
        return st

    def explain(self, top_k: int = 6) -> List[Dict[str, Any]]:
        """Features of the latest scored hour that are furthest from the training population (|z|)."""
        if self.last_features is None:
            return []
        z = self.model.standardise(self.last_features)
        order = np.argsort(-np.abs(z))[:top_k]
        from digitalsoma.human.vocabulary import PHYSIONET_MAP
        from digitalsoma.ontology.vocab import _UNIT_MAP
        out = []
        for i in order:
            name, val = self.model.names[i], float(self.last_features[i])
            item = {"feature": name, "label": describe_feature(name), "z": float(z[i])}
            if name in PHYSIONET_MAP:                       # latest values: show in canonical (SI) units
                key, factor = PHYSIONET_MAP[name]
                val, item["unit"] = val * factor, _UNIT_MAP.get(key, "")
            item["value"] = val
            out.append(item)
        return out


def attach_sepsis_model(ds, model: SepsisRiskModel, use_expert: bool = True,
                        oracle: Optional[Callable[[], bool]] = None) -> SepsisRiskSolver:
    """Register *model* on the twin as the ``sepsis_risk`` solver; returns the solver (also ``ds.sepsis``)."""
    solver = SepsisRiskSolver(ds, model, use_expert=use_expert, oracle=oracle)
    ds.register_method("sepsis_risk", solver, summary_keys=RISK_SUMMARY_KEYS)
    ds.sepsis = solver
    return solver


# ---------------------------------------------------------------------------
# Readable feature names
# ---------------------------------------------------------------------------
_LABEL = {
    "HR": "heart rate", "O2Sat": "oxygen saturation", "Temp": "temperature", "SBP": "systolic blood pressure",
    "MAP": "mean arterial pressure", "Resp": "respiratory rate", "HCO3": "bicarbonate", "BUN": "blood urea nitrogen",
    "Calcium": "calcium", "Chloride": "chloride", "Creatinine": "creatinine", "Glucose": "glucose", "Lactate": "lactate",
    "Magnesium": "magnesium", "Phosphate": "phosphate", "Potassium": "potassium", "Bilirubin_total": "total bilirubin",
    "Hct": "haematocrit", "Hgb": "haemoglobin", "WBC": "white cell count", "Platelets": "platelet count",
}
_SIMPLE = {"ICULOS": "hours since ICU admission", "Age": "age", "HospAdmTime": "time from hospital to ICU admission",
           "Gender": "sex code", "Unit1": "ICU unit 1 flag", "Unit2": "ICU unit 2 flag",
           "n_obs_6h_all": "number of measurements in the last 6 hours", "n_labs_12h": "lab measurements in the last 12 hours",
           "n_labs_distinct_24h": "different labs measured in the last 24 hours",
           "SIRS_count": "SIRS criteria met", "qSOFA_count": "qSOFA criteria met", "organ_flags": "organ-dysfunction flags",
           "n_vitals_abnormal": "abnormal vital signs", "hours_sirs2_run": "consecutive hours with 2+ SIRS criteria"}


def describe_feature(name: str) -> str:
    """Plain-language label for a model feature name."""
    if name in _SIMPLE:
        return _SIMPLE[name]
    if name in _LABEL:
        return _LABEL[name] + " (latest value)"
    for suf, txt in (("_m6", "6-hour mean"), ("_s6", "6-hour variability"), ("_d6", "change over 5 hours"),
                     ("_hrs_since", "hours since last measured"), ("_n6", "measurements in the last 6 hours"),
                     ("_n24", "measurements in the last 24 hours")):
        if name.endswith(suf) and name[: -len(suf)] in _LABEL:
            return f"{_LABEL[name[:-len(suf)]]}: {txt}"
    return name.replace("_", " ")
