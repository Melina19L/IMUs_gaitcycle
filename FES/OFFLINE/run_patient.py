"""Run every canonical offline analysis for one patient/task in one command.

Runs, in order, for the given subject + task:
  1. kinematics      -> plot_angles    (knee/hip/ankle per rep, fusion from config)
  2. gait detection  -> plot_gait       (annotation-free HS/TO on the shins)
  3. Freeze Index    -> plot_fi_rows    (FI per sensor over time + AUC)
  4. FI ranking      -> plot_ranking    (which sensor's FI separates FOG best, AUC)
  5. FOG detector    -> plot_fog_detector_bachlin  (annotation-free Bachlin, whole task)

Each step is independent: if one fails the others still run. All figures land in
figures/<SID>/. Cross-patient aggregate ranking is separate: plot_ranking_aggregated.py.

Usage:
    python3 run_patient.py FOG002 circuit8
    python3 run_patient.py FOG005 narrow
"""
import argparse
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

STEPS = [
    ("kinematics (joint angles)", "plot_angles"),
    ("gait detection (shins)",    "plot_gait"),
    ("Freeze Index per sensor",   "plot_fi_rows"),
    ("FI ranking per sensor (AUC)", "plot_ranking"),
    ("FOG detector (Bachlin)",    "plot_fog_detector_bachlin"),
]


def run(sid, task):
    ok, failed = [], []
    for label, mod_name in STEPS:
        print(f"\n=== {label}  [{mod_name}] ===")
        try:
            mod = __import__(mod_name)
            mod.main(sid, task)
            ok.append(mod_name)
        except Exception as e:
            print(f"  SKIP {mod_name}: {type(e).__name__}: {e}")
            traceback.print_exc()
            failed.append(mod_name)
    print(f"\n[{sid} {task}] done. ok={ok} failed={failed}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    run(a.subject, a.task)
