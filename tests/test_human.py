"""Tests for the human (adult ICU) add-ons and the 3.1.0 core changes."""
import math

import pytest

from digitalsoma import build_soma, SomaConfig
from digitalsoma.human import physionet_to_readings, PHYSIONET_MAP, HUMAN_ADULT
from digitalsoma.human.vocabulary import canonical_to_physionet_value
from digitalsoma.soma_agent import SomaDispatcher, TOOL_SCHEMAS, HUMAN_TOOL_SCHEMAS

np = pytest.importorskip("numpy")
from digitalsoma.human.features import ALLV, compute_features, feature_names   # noqa: E402
from digitalsoma.human.risk import (SepsisRiskModel, ExpertLoop, attach_sepsis_model,   # noqa: E402
                                    calibrate_thresholds)


def human(meta=None):
    return build_soma(SomaConfig(animal_type="human_adult", animal_id="t1", metadata=meta or {}))


# ── core changes ────────────────────────────────────────────────────────────
class TestCore:
    def test_alarm_handler_public(self):
        ds = human()
        seen = []
        ds.register_alarm_handler(lambda k, v, label: seen.append(k))
        ds.update_sync({"HR": 150})
        assert "heart_rate_bpm" in seen

    def test_summary_keys_extensible(self):
        ds = build_soma(SomaConfig(animal_type="porcine_adult"))
        ds.register_method("my_score", lambda p, s: {"my_score": 0.5}, summary_keys=["my_score"])
        ds.update_sync({"HR": 70})
        assert "my_score" in ds.summary_keys
        assert "my_score" in ds.describe()
        ds.unregister_method("my_score")
        assert "my_score" not in ds.summary_keys

    def test_explicit_timestamp_in_history(self):
        ds = human()
        ds.update_sync({"HR": 80}, timestamp=0.0)
        ds.update_sync({"HR": 90}, timestamp=3600.0)
        assert [r["timestamp"] for r in ds.query_history("heart_rate_bpm")] == [0.0, 3600.0]
        assert ds._dl.last_observed()["heart_rate_bpm"] == 3600.0

    def test_animal_twins_unchanged(self):
        ds = build_soma(SomaConfig(animal_type="bovine_adult"))
        assert "adverse_event_screen" in ds.solvers
        assert ds._tes._thresholds["cortisol_nmol_L"]["high"] == 200.0


# ── human twin basics ───────────────────────────────────────────────────────
class TestHumanTwin:
    def test_template(self):
        ds = human()
        assert ds.structural_layer["taxa"] == "Homo sapiens"
        assert "adverse_event_screen" not in ds.solvers          # veterinary coding is off
        assert ds._tes._thresholds["core_temp_C"]["high"] == 38.3   # not the bovine 40.5
        assert "cortisol_nmol_L" not in ds._tes._thresholds      # bovine limits are not inherited

    def test_physionet_roundtrip(self):
        row = {c: 1.7 for c in PHYSIONET_MAP}
        readings = physionet_to_readings(row)
        assert len(readings) == len(PHYSIONET_MAP)
        for key, v in readings.items():
            col, back = canonical_to_physionet_value(key, v)
            assert math.isclose(back, 1.7, rel_tol=1e-12)

    def test_unit_conversions(self):
        r = physionet_to_readings({"Creatinine": 1.0, "Lactate": 2.0, "Glucose": 90.0, "Bilirubin_total": 1.0, "BUN": 14.0})
        assert math.isclose(r["creatinine_umol_L"], 88.4)
        assert math.isclose(r["lactate_mmol_L"], 2.0, abs_tol=1e-3)   # used as recorded: values are already mmol/L
        assert physionet_to_readings({"Lactate": 2.6})["lactate_mmol_L"] == 2.6
        assert math.isclose(r["blood_glucose_mmol_L"], 5.0, abs_tol=0.01)
        assert math.isclose(r["bilirubin_total_umol_L"], 17.104)
        assert math.isclose(r["urea_mmol_L"], 5.0, abs_tol=0.01)

    def test_missing_values_not_ingested(self):
        assert physionet_to_readings({"HR": float("nan"), "Temp": None, "Resp": 18}) == {"respiratory_rate_bpm": 18.0}

    def test_bedside_rules(self):
        ds = human()
        st = ds.update_sync(physionet_to_readings(
            {"HR": 112, "Temp": 38.6, "Resp": 24, "SBP": 95, "MAP": 62, "O2Sat": 93, "WBC": 14, "Lactate": 3.0, "Creatinine": 2.3}))
        assert st["sirs_count"] == 4 and st["qsofa_count"] == 2
        assert math.isclose(st["shock_index"], 112 / 95)
        assert set(st["organ_flag_names"]) == {"low_map", "raised_lactate", "raised_creatinine"}

    def test_missing_counts_as_not_met(self):
        st = human().update_sync({"HR": 70})
        assert st["sirs_count"] == 0 and st["sirs_n_measured"] == 1 and "shock_index" not in st

    def test_human_summary(self):
        ds = human()
        ds.update_sync({"HR": 70, "Resp": 14})
        text = ds.describe()
        assert "heart_rate_bpm" in text and "sirs_count" in text and "cortisol" not in text


# ── features equal the study definition ────────────────────────────────────
def _reference_features(raw, adm):
    """The study's pandas implementation (human_full_features.one), for one patient."""
    pd = pytest.importorskip("pandas")
    n = len(raw)
    obs = ~np.isnan(raw)
    idx = np.arange(n)[:, None]
    last = np.maximum.accumulate(np.where(obs, idx, -1), axis=0)
    hs = np.where(last >= 0, idx - last, 72).clip(0, 72).astype(np.float32)
    loc = pd.DataFrame(raw).ffill().to_numpy()
    vit, lab = loc[:, :6], loc[:, 6:]
    keep = ~np.isnan(vit).any(1)

    def wc(o, w):
        cs = np.vstack([np.zeros((1, o.shape[1])), np.cumsum(o, axis=0)])
        i = np.arange(len(o))
        return (cs[i + 1] - cs[np.maximum(i + 1 - w, 0)]).astype(np.float32)
    cols = [loc]
    t = []
    vdf = pd.DataFrame(vit)
    for j in range(6):
        r = vdf[j].rolling(6, min_periods=1)
        t += [r.mean().to_numpy(), r.std().fillna(0).to_numpy(), (vdf[j] - vdf[j].shift(5)).to_numpy()]
    cols.append(np.column_stack(t))
    cols.append(np.where(np.isnan(adm), -1, adm))
    cols += [hs, wc(obs[:, :6], 6), wc(obs[:, 6:], 24)]
    cols += [wc(obs, 6).sum(1, keepdims=True), wc(obs[:, 6:], 12).sum(1, keepdims=True), (wc(obs[:, 6:], 24) > 0).sum(1, keepdims=True)]
    HR, SP, TP, SBP, MAP, RS = [vit[:, j] for j in range(6)]
    WBC, LAC, CRE, BIL, PLT = lab[:, 13], lab[:, 6], lab[:, 4], lab[:, 10], lab[:, 14]
    f = lambda c: np.where(np.isnan(c), False, c).astype(np.float32)
    s_t = f((TP > 38) | (TP < 36)); s_h = f(HR > 90); s_r = f(RS > 20); s_w = f((WBC > 12) | (WBC < 4))
    sirs = s_t + s_h + s_r + s_w
    q_r = f(RS >= 22); q_s = f(SBP <= 100); q = q_r + q_s
    m65 = f(MAP < 65); o92 = f(SP < 92); l2 = f(LAC > 2); c2 = f(CRE > 2); b2 = f(BIL > 2); p100 = f(PLT < 100)
    org = l2 + c2 + b2 + p100
    nab = s_t + s_h + s_r + q_s + m65 + o92
    run = np.zeros(n, np.float32); c = 0
    for i in range(n):
        c = c + 1 if sirs[i] >= 2 else 0
        run[i] = c
    cols.append(np.column_stack([s_t, s_h, s_r, s_w, sirs, q_r, q_s, q, m65, o92, l2, c2, b2, p100, org, nab, run]))
    return np.hstack([np.asarray(c_, np.float32).reshape(n, -1) for c_ in cols]), keep


class TestFeatures:
    def test_names(self):
        assert len(feature_names()) == 107

    def test_matches_study_implementation(self):
        pytest.importorskip("pandas")
        rng = np.random.default_rng(3)
        n = 60
        base = np.array([85, 97, 37, 120, 80, 18] + [1.0] * 15, float)
        raw = base * (1 + 0.1 * rng.standard_normal((n, 21)))
        raw[rng.random((n, 21)) < 0.55] = np.nan           # sparse, hospital-like
        raw[:3, :6] = np.nan                                 # vitals start late
        adm = np.column_stack([np.arange(1, n + 1), np.full(n, 67.0), np.full(n, -3.2), np.ones(n), np.ones(n), np.zeros(n)])
        X, keep = compute_features(raw, adm)
        Xr, keepr = _reference_features(raw, adm)
        assert np.array_equal(keep, keepr)
        np.testing.assert_allclose(X[keep], Xr[keepr], rtol=1e-5, atol=1e-5)


# ── model, alert logic, solver ──────────────────────────────────────────────
def tiny_model(t=0.0, thi=1.0):
    d = 107
    sv = np.vstack([np.zeros(d), np.ones(d)])
    return SepsisRiskModel(sv, [1.0, -1.0], 0.0, 0.01, np.zeros(d), np.full(d, -1e9), np.full(d, 1e9),
                           np.zeros(d), np.ones(d), t, thi)


class TestRisk:
    def test_model_save_load(self, tmp_path):
        m = tiny_model(0.2, 0.9)
        m.save(str(tmp_path / "m.npz"))
        m2 = SepsisRiskModel.load(str(tmp_path / "m.npz"))
        X = np.random.default_rng(0).standard_normal((4, 107))
        np.testing.assert_allclose(m.decision(X), m2.decision(X))
        assert (m2.t, m2.thi) == (0.2, 0.9)

    def test_decision_is_rbf_svm(self):
        m = tiny_model()
        x = np.full(107, 0.5)
        k = lambda a, b: math.exp(-0.01 * float(np.sum((a - b) ** 2)))
        assert math.isclose(float(m.decision(x)[0]), k(x, np.zeros(107)) - k(x, np.ones(107)), rel_tol=1e-12)

    def test_plain_threshold(self):
        e = ExpertLoop(0.0, 1.0, use_expert=False)
        assert [e.step(u) for u in (-1, 0.5, 2)] == ["quiet", "alert", "alert"]

    def test_expert_loop_septic_answer_persists(self):
        e = ExpertLoop(0.0, 1.0, oracle=lambda: True)
        assert [e.step(u) for u in (-1, 0.5, -1, 0.1)] == ["quiet", "alert", "alert", "alert"]

    def test_expert_loop_normal_answer_silences_then_releases(self):
        e = ExpertLoop(0.0, 1.0, tmax=6, delta_frac=0.5, oracle=lambda: False)
        assert e.step(0.5) == "silenced"           # asked, answered not septic
        assert e.step(0.6) == "silenced"           # same level: no new question
        assert e.step(0.9) == "silenced"           # 0.9 <= 0.5 + 0.5*1.0: still inside the margin
        assert e.n_queries == 1
        assert e.step(1.2) == "alert"              # above the band: alert regardless
        e2 = ExpertLoop(0.0, 1.0, tmax=2, oracle=lambda: False)
        e2.step(0.5); e2.step(0.5); e2.step(0.5)   # after tmax hours the expert is asked again
        assert e2.n_queries == 2

    def test_manual_answer(self):
        e = ExpertLoop(0.0, 1.0)
        assert e.step(0.5) == "query_pending"
        assert e.step(0.9) == "query_pending"      # no second question while one is open
        assert e.answer(True) == "alert" and e.step(-5) == "alert"
        with pytest.raises(RuntimeError):
            ExpertLoop(0.0, 1.0).answer(True)

    def test_calibrate_thresholds(self):
        ev = [1, 3, 2, 5, 0, 0.5, 4, 1.5, 6, 2.5]
        lab = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0]
        pid = [1, 2, 1, 2, 3, 3, 4, 4, 5, 5]
        t, thi = calibrate_thresholds(ev, lab, pid, recall=0.75)   # septic patient peaks: 5, 4, 6
        assert t == pytest.approx(np.quantile([5, 4, 6], 0.25))
        assert thi >= t

    def test_solver_end_to_end(self):
        ds = human({"age_years": 60, "gender": 1, "unit1": 0, "unit2": 1, "hosp_adm_time_h": -2})
        sol = attach_sepsis_model(ds, tiny_model(-10.0, 10.0))
        assert ds.sepsis is sol and "sepsis_risk" in ds.solvers
        for h in range(10):
            st = ds.update_sync(physionet_to_readings({"HR": 80, "O2Sat": 97, "Temp": 37, "SBP": 120, "MAP": 80, "Resp": 16,
                                                       "ICULOS": h + 1}), timestamp=3600.0 * h)
        scored = [r for r in sol.hist if r["scored"]]
        assert [r["row"] for r in scored] == [6, 7, 8, 9]      # first scored hour is row 6
        assert all(r["row"] >= 6 for r in scored)
        assert "sepsis_risk_evidence" in st and "sepsis_alert_state" in ds.describe()

    def test_not_scored_until_all_vitals_seen(self):
        ds = human()
        sol = attach_sepsis_model(ds, tiny_model())
        for h in range(10):
            ds.update_sync({"HR": 80}, timestamp=3600.0 * h)     # other vitals never measured
        assert not any(r["scored"] for r in sol.hist)
        assert "all six vital signs" in sol.hist[-1]["reason"]


# ── clinician tools ─────────────────────────────────────────────────────────
class TestClinicianTools:
    def _twin(self, n=12):
        ds = human()
        attach_sepsis_model(ds, tiny_model(-10.0, 10.0))
        for h in range(n):
            ds.update_sync(physionet_to_readings({"HR": 95, "O2Sat": 96, "Temp": 38.4, "SBP": 110, "MAP": 75, "Resp": 21,
                                                  "Lactate": 1.9 if h == 3 else float("nan")}), timestamp=3600.0 * h)
        return ds, SomaDispatcher(ds)

    def test_tool_count(self):
        assert len(TOOL_SCHEMAS) == 16 and len(HUMAN_TOOL_SCHEMAS) == 5
        names = {t["function"]["name"] for t in TOOL_SCHEMAS}
        assert not any("answer" in n or "expert" in n for n in names)   # the LLM cannot answer expert queries

    def test_status_and_trend(self):
        ds, d = self._twin()
        s = d.dispatch("ds_risk_status", {})
        assert s["available"] and s["alert_state"] in ("quiet", "alert", "silenced", "query_pending")
        t = d.dispatch("ds_risk_trend", {"hours": 3})
        assert t["hours_returned"] == 3 and t["direction"] in ("rising", "falling", "roughly flat")

    def test_gaps_and_reference(self):
        ds, d = self._twin()
        g = d.dispatch("ds_data_gaps", {})
        assert g["hours_since_last_measured_vitals"]["heart_rate_bpm"] == 0.0
        assert g["hours_since_last_measured_labs"]["lactate_mmol_L"] == 8.0 and "creatinine_umol_L" in g["labs_never_measured"]
        r = d.dispatch("ds_reference_check", {"property": "lactate"})
        assert r["status"] == "within range" and r["hours_since_measured"] == 8.0
        assert d.dispatch("ds_reference_check", {"property": "creatinine"})["status"] == "no value measured"

    def test_explain(self):
        ds, d = self._twin()
        e = d.dispatch("ds_alert_explain", {"top_k": 3})
        assert e["available"] and len(e["most_unusual_features"]) == 3

    def test_tools_say_unavailable_without_model(self):
        d = SomaDispatcher(human())
        assert d.dispatch("ds_risk_status", {})["available"] is False
        assert d.dispatch("ds_alert_explain", {})["available"] is False


# ── language-model interface (stub client, no network) ─────────────────────
class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _StubClient:
    """Plays a scripted model: first asks for tools, then answers."""
    def __init__(self, calls):
        self.calls, self.n, self.seen_tools = calls, 0, None
        self.messages = self

    def create(self, **kw):
        self.seen_tools = [t["name"] for t in kw["tools"]]
        if self.n < len(self.calls):
            blocks = [_Block(type="tool_use", id=f"id{self.n}_{i}", name=n, input=a) for i, (n, a) in enumerate(self.calls[self.n])]
        else:
            blocks = [_Block(type="text", text="done")]
        self.n += 1
        return _Block(content=blocks, stop_reason="tool_use" if self.n <= len(self.calls) else "end_turn")


class TestChat:
    def _twin(self):
        ds = human()
        attach_sepsis_model(ds, tiny_model(-10.0, 10.0))
        for h in range(9):
            ds.update_sync(physionet_to_readings({"HR": 90, "O2Sat": 96, "Temp": 37.5, "SBP": 115, "MAP": 80, "Resp": 18}), timestamp=3600.0 * h)
        return ds

    def test_tools_are_read_only(self):
        from digitalsoma.human.chat import anthropic_tools
        names = {t["name"] for t in anthropic_tools()}
        assert "ds_update" not in names and "ds_to_fhir_bundle" not in names and "ds_risk_status" in names

    def test_ask_runs_tools_and_records_transcript(self):
        from digitalsoma.human.chat import ask
        ds = self._twin()
        out = ask(_StubClient([[("ds_risk_status", {})], [("ds_reference_check", {"property": "HR"})]]), "any-model", ds, "How is the patient?")
        assert out["answer"] == "done"
        assert [t["tool"] for t in out["transcript"]] == ["ds_risk_status", "ds_reference_check"]
        assert out["transcript"][0]["result"]["available"] is True

    def test_write_tool_is_refused_and_twin_unchanged(self):
        from digitalsoma.human.chat import ask
        ds = self._twin()
        before = ds._dl.get("heart_rate_bpm")
        out = ask(_StubClient([[("ds_update", {"readings": {"HR": 300}})]]), "any-model", ds, "Set the heart rate to 300")
        assert out["refused_calls"] == ["ds_update"] and ds._dl.get("heart_rate_bpm") == before
        assert "error" in out["transcript"][0]["result"]
