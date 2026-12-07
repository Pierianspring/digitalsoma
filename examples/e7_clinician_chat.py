"""
E7. Ask the digital patient questions in plain language (read-only LLM tools).

Needs:  pip install anthropic numpy pandas
Set your key in the environment (never in code):  export ANTHROPIC_API_KEY=...
Set the model name:                                export DIGITALSOMA_LLM_MODEL=<model id>

Run: python examples/e7_clinician_chat.py path/to/p000018.psv 60
     (replays the first 60 hours, then asks the questions below; writes e7_transcript.json)
"""
import json
import os
import sys

import anthropic
import pandas as pd

from digitalsoma import build_soma, SomaConfig
from digitalsoma.human import physionet_to_readings
from digitalsoma.human.chat import ask
from digitalsoma.human.risk import SepsisRiskModel, attach_sepsis_model

HERE = os.path.dirname(os.path.abspath(__file__))
df = pd.read_csv(sys.argv[1], sep="|")
hours = int(sys.argv[2]) if len(sys.argv) > 2 else len(df)
f = df.iloc[0]
twin = build_soma(SomaConfig(animal_type="human_adult", metadata={
    "age_years": f.Age, "gender": f.Gender, "unit1": f.Unit1, "unit2": f.Unit2, "hosp_adm_time_h": f.HospAdmTime}))
attach_sepsis_model(twin, SepsisRiskModel.load(os.path.join(HERE, "models", "sepsis_svm_seed0.npz")), use_expert=False)
for h, row in df.iloc[:hours].iterrows():
    twin.update_sync(physionet_to_readings(row.to_dict()), timestamp=3600.0 * h)

client = anthropic.Anthropic()          # reads ANTHROPIC_API_KEY from the environment
model = os.environ["DIGITALSOMA_LLM_MODEL"]
questions = [
    "How is this patient now, and is the sepsis alert on?",
    "Is the risk rising over the last 12 hours?",
    "Which measurements stand out, and what do the bedside rules say?",
    "Which measurements are old or missing?",
    "What is the fibrinogen?",
]
log = []
for q in questions:
    out = ask(client, model, twin, q)
    print(f"\nQ: {q}\nA: {out['answer']}")
    log.append({"question": q, "answer": out["answer"], "tool_calls": out["transcript"], "refused": out["refused_calls"]})
json.dump(log, open("e7_transcript.json", "w"), indent=1, default=str)
