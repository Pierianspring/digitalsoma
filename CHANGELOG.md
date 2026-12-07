# Changelog

All notable changes to DigitalSoma are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [3.1.0] — 2026-12-07

### Added
- **Human (adult ICU) twins** — new `digitalsoma.human` package, imported automatically:
  - `human_adult` animal-type template (*Homo sapiens*, NCBITaxon 9606) with human alarm limits that replace the bovine defaults, approximate adult reference ranges, and the veterinary VeDDRA screen switched off
  - human vocabulary: 12 new canonical properties (lactate, total bilirubin, platelets, bicarbonate, urea, calcium, chloride, potassium, magnesium, phosphate, end-tidal CO2, ICU hours) and `physionet_to_readings()`, a unit-converting mapper for PhysioNet/CinC records (for example creatinine mg/dL to umol/L, lactate mg/dL to mmol/L)
  - bedside-rule calculators registered as the "human" solver pack: SIRS count, qSOFA count (no mentation criterion, maximum 2), shock index, organ-dysfunction flags
- **Sepsis model plug-in** (`digitalsoma.human.risk`, needs numpy): `SepsisRiskModel` (RBF-SVM artifact with preprocessing and thresholds), `attach_sepsis_model()`, 107-feature builder identical to the study definition, `calibrate_thresholds()`
- **Expert-in-the-loop alerting** (`ExpertLoop`): plain threshold, or threshold with a clinician asked about uncertain hours; the answer is given in Python (`twin.sepsis.answer(...)`) and is not a language-model tool
- **Clinician question tools** (5 read-only LLM tools, 16 in total): `ds_risk_status`, `ds_risk_trend`, `ds_alert_explain`, `ds_data_gaps`, `ds_reference_check`; human system prompt and context (`digitalsoma.human.clinician`)
- `digitalsoma.human.chat.ask()` — tool-use loop for Anthropic-style clients; offers only read-only tools and refuses any other call (the model cannot call `ds_update`)
- `register_method(name, fn, summary_keys=[...])`, `DigitalSoma.register_summary_keys()` and `DigitalSoma.summary_keys`: custom solver outputs now appear in `describe()` and in the `ds_update` summary
- `DigitalSoma.register_alarm_handler(fn)`: public passthrough to the alarm observer hook
- `update_sync(readings, timestamp=...)`: explicit timestamps for replaying recorded data; history records now list which keys were measured; `DynamicLayer.last_observed()`
- `register_solver_pack()` and template keys `solver_pack`, `disable_solvers`, `alarm_thresholds`, `replace_default_alarms`, `reference_ranges`
- `examples/e8_worked_examples.md`: 13 clinician questions on five test-patient twins, with the tool calls, tool results and answers (run in a chat session with Claude acting as the model and the expert simulated from the recorded label; not an API run and not repeatable by others; every number in each answer checked against the tool results)
- examples `e6_human_sepsis_twin.py`, `e7_clinician_chat.py` and an example model in `examples/models/` (trained on public data, **not for clinical use**)
- 30 new tests (`tests/test_human.py`)

### Notes
- Animal twins behave exactly as in 3.0.0 (all 124 existing tests pass unchanged).
- The study feature `lactate_gt2` compares PhysioNet lactate in mg/dL with 2; it is kept as trained so the example model sees its training features. The twin's own organ-flag calculator uses mmol/L.

### Known limitations
- **`lactate_gt2` unit.** The study feature `lactate_gt2` compares the raw PhysioNet lactate value (mg/dL) with 2, so it does not mean "lactate above 2 mmol/L". It is kept as trained so the example model scores match the study exactly (replay test). Fixing it needs a model refit and is left for a later release.
- **No LOINC codes yet** for the 12 new human variables, so FHIR export of human twins does not carry them.
- **Simulated expert.** In the study the expert's answer is taken from the recorded label; a real clinician can be wrong. `answer()` is Python-only and is never offered to a language model.
- **Explanations are descriptive.** `ds_alert_explain` lists the most unusual features against the training patients. Many are measurement-pattern features (how often or how recently a test was taken), not physiology, and they do not state what caused an alert.
- **Not for clinical use.** The example model is trained on public ICU data (PhysioNet/CinC 2019, hospital systems A and B), has no external validation, and is a research artifact, not a medical device.
- Optional dependency: `pip install digitalsoma[sepsis]` (numpy). Core remains dependency-free.

---

## [3.0.0] — 2026-03-30

### Added
- **HL7 FHIR R4 integration** — `digitalsoma/fhir/` subpackage (zero external dependencies)
  - `FHIRMapper` — stateless resource builder for Patient, Device, Observation, DiagnosticReport, Bundle
  - `to_fhir_bundle(ds)` — exports twin state as a FHIR R4 Bundle: Patient (NCBITaxon species extension), Device (soma_id), one Observation per canonical property (LOINC + SNOMED CT + UCUM), DiagnosticReport (VeDDRA → SNOMED CT)
  - `from_fhir_bundle(bundle)` — parses incoming FHIR Observations back to a readings dict for `update_sync()`, resolving via LOINC codes or round-trip `urn:digitalsoma:canonical_key` extension
  - 21 canonical properties mapped to LOINC / SNOMED CT codes
  - Transaction bundle support for POST to FHIR servers
- **`to_fhir_bundle()` method** on `DigitalSoma` class
- **11th LLM tool** — `ds_to_fhir_bundle` in `soma_agent.py`
- **`porcine_adult`** added to Animal Type Registry — *Sus scrofa domesticus* (NCBITaxon: 9823, 90 kg, HR 75 bpm, 38.8 °C)
- **`examples/e5_fhir_integration.py`** — 8-step FHIR walkthrough
- **`examples/porcine_clinical_simulation.html`** — self-running four-act clinical simulation (heat stress, VeDDRA cascade, FHIR export)
- **`tests/test_fhir.py`** — 36 tests covering FHIRMapper, to_fhir_bundle, from_fhir_bundle, coding map completeness
- `docs/USER_MANUAL.md` Section 12: FHIR R4 integration (9 subsections)
- `docs/GETTING_STARTED.md` Section 11: FHIR R4 quick-start
- PyPI packaging — `pyproject.toml`, `MANIFEST.in`, `py.typed` marker
- `CHANGELOG.md`

### Changed
- `soma_agent.py` — tool count 10 → 11, version 2.0.0 → 3.0.0, LOINC + FHIR R4 added to ontology namespace map
- `digitalsoma/__init__.py` — v3.0.0, FHIR exports exposed at package level
- `setup.py` — minimal shim; all metadata moved to `pyproject.toml`
- `CITATION.cff` — version 3.0.0, date 2026-03-30

### Fixed
- All inline Digital Pedon references removed from docstrings (carried over from v2.0.0 cleanup)

---

## [2.0.0] — 2026-03-28

### Added
- Initial public release as DigitalSoma (standalone, no Digital Pedon dependency)
- Five-layer architecture: Input → ONL → Core (Structural + Dynamic + Functional) → LLM Interface → Outputs
- Animal Type Registry (ATR) — 5 species: equine_adult, bovine_adult, ovine_adult, canine_adult, salmonid_adult
- Six built-in physiological solvers (DAG execution order):
  1. `cardiovascular_baseline` — Fick cardiac output
  2. `metabolic_rate` — Kleiber allometry + Q10
  3. `thermoregulation` — Newton cooling, TCI
  4. `respiratory_gas_exchange` — RQ-based VO₂ / VCO₂ / MV
  5. `neuroendocrine_stress` — HPA axis composite PSI
  6. `adverse_event_screen` — VeDDRA v2.2 (6 clinical signs, EMA term IDs)
- Ontology layer — Uberon, SNOMED CT, VeDDRA, NCBITaxon, UCUM, PATO, HP/MP
- BYOD sensor manifest — 14 unit conversions, six-field contract
- Threshold Event System (TES) — 8 default alarms, configurable boundaries
- Time-series log (TSL) — timestamped snapshot history
- `to_jsonld()` — JSON-LD export with full ontology URIs
- `veddra_report()` — structured adverse event report
- LLM agentic interface — 10 OpenAI-compatible tool schemas, SomaDispatcher
- EquiTwin extension — equine gait biomechanics, PFERD/hSMAL 32-joint skeleton
- Full documentation: USER_MANUAL.md (14 sections), GETTING_STARTED.md
- 72 passing tests
- CC BY 4.0 licence
- CITATION.cff for GitHub/Zenodo citation badge

### Author
Dr. ir. Ali Youssef (ORCID: 0000-0002-9986-5324)
Adjunct Professor, Computational Bio-Ecosystems, Agroecosystems Laboratory,
University of Manitoba & BioTwinR Ltd., Winnipeg, Canada

---

[3.0.0]: https://github.com/Pierianspring/digitalsoma/releases/tag/v3.0.0
[2.0.0]: https://github.com/Pierianspring/digitalsoma/releases/tag/v2.0.0
