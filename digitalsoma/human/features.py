"""
human/features.py — the 107 hourly features used by the sepsis model, built from
a twin's own observation history (numpy only).

The definitions are those of the study (PhysioNet/CinC 2019 analysis):
last-observation-carried-forward values, 6-hour trends of the six vitals,
admission fields, measurement-pattern features and bedside-rule flags.
Inputs are in PhysioNet units; the twin converts from canonical units first.

Note on lactate: PhysioNet documents lactate as mg/dL, but the recorded values behave
as mmol/L (median about 1.5), so ``lactate_gt2`` means "lactate above 2 mmol/L" and
the twin's own organ-flag calculator uses the same value without conversion.
"""
from __future__ import annotations

from typing import List, Tuple

import numpy as np

V = ["HR", "O2Sat", "Temp", "SBP", "MAP", "Resp"]
L15 = ["HCO3", "BUN", "Calcium", "Chloride", "Creatinine", "Glucose", "Lactate", "Magnesium",
       "Phosphate", "Potassium", "Bilirubin_total", "Hct", "Hgb", "WBC", "Platelets"]
ALLV = V + L15


def feature_names() -> List[str]:
    n: List[str] = []
    n += V + L15
    for v in V:
        n += [v + "_m6", v + "_s6", v + "_d6"]
    n += ["ICULOS", "Age", "HospAdmTime", "Gender", "Unit1", "Unit2"]
    n += [v + "_hrs_since" for v in ALLV]
    n += [v + "_n6" for v in V]
    n += [l + "_n24" for l in L15]
    n += ["n_obs_6h_all", "n_labs_12h", "n_labs_distinct_24h"]
    n += ["SIRS_temp", "SIRS_hr", "SIRS_resp", "SIRS_wbc", "SIRS_count", "qSOFA_resp", "qSOFA_sbp",
          "qSOFA_count", "MAP_lt65", "SpO2_lt92", "lactate_gt2", "creat_gt2", "bili_gt2", "plt_lt100",
          "organ_flags", "n_vitals_abnormal", "hours_sirs2_run"]
    return n


def _locf_since(a: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    n = len(a)
    obs = ~np.isnan(a)
    idx = np.arange(n)[:, None]
    last = np.maximum.accumulate(np.where(obs, idx, -1), axis=0)
    hs = np.where(last >= 0, idx - last, 72).clip(0, 72).astype(np.float32)
    return hs, obs


def _window_count(obs: np.ndarray, w: int) -> np.ndarray:
    cs = np.vstack([np.zeros((1, obs.shape[1])), np.cumsum(obs, axis=0)])
    n = len(obs)
    i = np.arange(n)
    return (cs[i + 1] - cs[np.maximum(i + 1 - w, 0)]).astype(np.float32)


def _ffill(a: np.ndarray) -> np.ndarray:
    n = len(a)
    obs = ~np.isnan(a)
    idx = np.arange(n)[:, None]
    last = np.maximum.accumulate(np.where(obs, idx, -1), axis=0)
    out = np.take_along_axis(a, np.maximum(last, 0), axis=0)
    return np.where(last >= 0, out, np.nan)


def _rolling6(col: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Rolling mean and sample std, window 6, min_periods=1 (NaN ignored; std of <2 values is 0)."""
    n = len(col)
    m = np.zeros(n)
    s = np.zeros(n)
    for i in range(n):
        w = col[max(0, i - 5): i + 1]
        w = w[~np.isnan(w)]
        m[i] = w.mean() if len(w) else np.nan
        s[i] = w.std(ddof=1) if len(w) > 1 else 0.0
    return m, s


def compute_features(raw: np.ndarray, adm: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    raw : (n, 21) hourly measurements in PhysioNet units, columns ALLV, NaN = not measured
    adm : (n, 6) [ICULOS, Age, HospAdmTime, Gender, Unit1, Unit2], NaN allowed
    Returns (X, keep): X is (n, 107) float32 (all rows), keep marks rows where all six
    vitals have been observed at least once.
    """
    n = len(raw)
    hs, obs = _locf_since(raw)
    loc = _ffill(raw)
    vit, lab = loc[:, :6], loc[:, 6:]
    keep = ~np.isnan(vit).any(1)
    cols = [loc]
    t = []
    for j in range(6):
        m, s = _rolling6(vit[:, j])
        d = vit[:, j].copy()
        d[5:] = vit[5:, j] - vit[:-5, j]
        d[:5] = np.nan
        t += [m, s, d]
    cols.append(np.column_stack(t))
    cols.append(np.where(np.isnan(adm), -1, adm))
    cols.append(hs)
    cols.append(_window_count(obs[:, :6], 6))
    cols.append(_window_count(obs[:, 6:], 24))
    allobs6 = _window_count(obs, 6).sum(1, keepdims=True)
    labs12 = _window_count(obs[:, 6:], 12).sum(1, keepdims=True)
    labd24 = (_window_count(obs[:, 6:], 24) > 0).sum(1, keepdims=True)
    cols += [allobs6, labs12, labd24]
    HR, SP, TP, SBP, MAP, RS = [vit[:, j] for j in range(6)]
    WBC, LAC, CRE, BIL, PLT = lab[:, 13], lab[:, 6], lab[:, 4], lab[:, 10], lab[:, 14]

    def f(c):
        return np.where(np.isnan(c), False, c).astype(np.float32)

    with np.errstate(invalid="ignore"):
        s_t = f((TP > 38) | (TP < 36)); s_h = f(HR > 90); s_r = f(RS > 20); s_w = f((WBC > 12) | (WBC < 4))
        sirs = s_t + s_h + s_r + s_w
        q_r = f(RS >= 22); q_s = f(SBP <= 100); q = q_r + q_s
        m65 = f(MAP < 65); o92 = f(SP < 92); l2 = f(LAC > 2); c2 = f(CRE > 2); b2 = f(BIL > 2); p100 = f(PLT < 100)
    org = l2 + c2 + b2 + p100
    nab = s_t + s_h + s_r + q_s + m65 + o92
    run = np.zeros(n, np.float32)
    c = 0
    for i in range(n):
        c = c + 1 if sirs[i] >= 2 else 0
        run[i] = c
    cols.append(np.column_stack([s_t, s_h, s_r, s_w, sirs, q_r, q_s, q, m65, o92, l2, c2, b2, p100, org, nab, run]))
    X = np.hstack([np.asarray(c_, np.float32).reshape(n, -1) for c_ in cols])
    return X, keep
