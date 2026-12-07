"""
E6. Human ICU twin with the sepsis risk model and expert-in-the-loop alerting.

Replays one PhysioNet/CinC 2019 patient file hour by hour into a human_adult twin.
The example model is trained on public data and is NOT for clinical use.

Run: python examples/e6_human_sepsis_twin.py path/to/p000018.psv
(needs numpy and pandas)
"""
import os
import sys

import pandas as pd

from digitalsoma import build_soma, SomaConfig
from digitalsoma.human import physionet_to_readings
from digitalsoma.human.risk import SepsisRiskModel, attach_sepsis_model

HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.read_csv(sys.argv[1], sep="|")
first = df.iloc[0]
twin = build_soma(SomaConfig(
    animal_type="human_adult", animal_id=os.path.basename(sys.argv[1]),
    metadata={"age_years": first.Age, "gender": first.Gender, "unit1": first.Unit1,
              "unit2": first.Unit2, "hosp_adm_time_h": first.HospAdmTime}))

model = SepsisRiskModel.load(os.path.join(HERE, "models", "sepsis_svm_seed0.npz"))
# In this replay the "expert" is the recorded sepsis label (as in the study). In a ward, leave
# oracle unset: uncertain hours become "query_pending" until a clinician calls twin.sepsis.answer(...).
state_now = {"label": 0}
risk = attach_sepsis_model(twin, model, use_expert=True, oracle=lambda: state_now["label"] == 1)

for hour, row in df.iterrows():
    state_now["label"] = int(row.SepsisLabel)
    twin.update_sync(physionet_to_readings(row.to_dict()), timestamp=3600.0 * hour)
    rec = risk.hist[-1]
    if rec["scored"] and (hour % 12 == 0 or rec["state"] == "alert"):
        print(f"hour {hour:3d}  evidence {rec['evidence']:+.2f}  state {rec['state']}")

print()
print(twin.describe())
print("expert questions asked:", risk.expert.n_queries)
