"""
digitalsoma.human — human (adult ICU) add-ons for DigitalSoma.

Importing this package registers:
    * the human clinical vocabulary          (vocabulary.py)
    * the ``human_adult`` animal-type template (template.py)
    * the "human" solver pack: SIRS, qSOFA, shock index, organ flags (solvers.py)

Sepsis model plug-in and expert-in-the-loop alerting live in ``risk.py``;
clinician question helpers for the language-model tools in ``clinician.py``.
"""
from digitalsoma.human.vocabulary import (
    register_human_vocabulary, physionet_to_readings, PHYSIONET_MAP,
)
from digitalsoma.human.template import HUMAN_ADULT, HUMAN_ALARM_THRESHOLDS, HUMAN_REFERENCE_RANGES
from digitalsoma.human.solvers import human_solver_pack
from digitalsoma.soma_api import register_animal_type, register_solver_pack

register_human_vocabulary()
register_animal_type("human_adult", HUMAN_ADULT)
register_solver_pack("human", human_solver_pack)

__all__ = ["register_human_vocabulary", "physionet_to_readings", "PHYSIONET_MAP",
           "HUMAN_ADULT", "HUMAN_ALARM_THRESHOLDS", "HUMAN_REFERENCE_RANGES", "human_solver_pack"]
