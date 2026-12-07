"""Cross-subject, cross-task aggregated FOG sensor ranking.

Pools FI values across ALL subjects and tasks with at least one annotated FOG
span, grouping left/right of each segment into a single category. Answers:

    "Which BODY-PART (shin / thigh / foot / pelvis / cervical / wrist)
     discriminates FOG best, ignoring side?"

For each segment, all FI samples falling inside any annotated FOG span across
the dataset are collected as the FOG class; all FI samples in annotated
non-FOG activity (with a +-FOG_GUARD seconds guard around FOG) form the
NEGATIVE class. Cohen's d and AUC are then computed on these pooled
distributions, plotted as one bar per segment.

Sides aggregated:
    shin     = COM_R_shin   + COM_L_shin
    thigh    = COM_R_thigh  + COM_L_thigh
    foot     = WIMU_R_foot  + WIMU_L_foot
    pelvis   = WIMU_pelvis
    cervical = WIMU_cervical
    wrist    = WIMU_wrist

Subjects scanned: all in config.SUBJECTS. Tasks scanned: all in config.TASKS
that have an EAF on disk AND at least one FOG span.

Usage:
    python plot_ranking_aggregated.py
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import SUBJECTS, TASKS, resolve

FOG_GUARD = 2.0          # s, exclude +-this around FOG from the negatives

# (segment label, [sensor names produced by compute_fi_full to pool])
SEGMENTS = [
    ("shin",     ["COM_R_shin", "COM_L_shin"]),
    ("thigh",    ["COM_R_thigh", "COM_L_thigh"]),
    ("foot",     ["WIMU_R_foot", "WIMU_L_foot"]),
    ("pelvis",   ["WIMU_pelvis"]),
    ("cervical", ["WIMU_cervical"]),
    ("wrist",    ["WIMU_wrist"]),
]


def main():
    pool_fog = {seg: [] for seg, _ in SEGMENTS}
    pool_neg = {seg: [] for seg, _ in SEGMENTS}
    pool_turn = {seg: [] for seg, _ in SEGMENTS}
    contributions = []

    for sid in SUBJECTS:
        for task in TASKS:
            try:
                cfg = resolve(sid, task)
            except KeyError:
                continue
            if not os.path.exists(cfg["h5_path"]):
                continue
            if not os.path.exists(cfg["eaf_path"]):
                continue
            annots = C.parse_eaf(cfg["eaf_path"])
            fog = C.fog_spans(annots)
            if not fog:
                continue                       # need at least one FOG span
            task_neg = C.task_spans(annots)
            turn = C.turn_spans(annots)
            guard = [(a - FOG_GUARD, b + FOG_GUARD) for a, b in fog]
            try:
                fis = C.compute_fi_full(cfg)
            except Exception as e:
                print(f"[SKIP {sid} {task}] {type(e).__name__}: {e}")
                continue

            added = 0
            for seg, sensors in SEGMENTS:
                for name in sensors:
                    if name not in fis:
                        continue
                    t, fi = fis[name]
                    if not len(fi):
                        continue
                    m_fog = C.spans_mask(t, fog)
                    m_neg = C.spans_mask(t, task_neg) & ~C.spans_mask(t, guard)
                    m_turn = C.spans_mask(t, turn) & ~C.spans_mask(t, guard)
                    pool_fog[seg].append(fi[m_fog])
                    pool_neg[seg].append(fi[m_neg])
                    pool_turn[seg].append(fi[m_turn])
                    added += 1
            print(f"[{sid:7s} {task:9s}] FOG spans={len(fog)} "
                  f"pooled {added} sensor channels")
            contributions.append((sid, task, len(fog)))

    # ---- compute Cohen's d + AUC for each segment ------------------------
    rows = []
    for seg, _ in SEGMENTS:
        f_arr = np.concatenate(pool_fog[seg]) if pool_fog[seg] else np.array([])
        n_arr = np.concatenate(pool_neg[seg]) if pool_neg[seg] else np.array([])
        u_arr = np.concatenate(pool_turn[seg]) if pool_turn[seg] else np.array([])
        d_t, auc_t = C.cohen_d_auc(f_arr, n_arr)
        d_u, auc_u = C.cohen_d_auc(f_arr, u_arr)
        rows.append((seg, len(f_arr), len(n_arr), len(u_arr),
                     d_t, auc_t, d_u, auc_u))

    rows.sort(key=lambda r: r[7], reverse=True)       # sort by AUC_turn

    print(f"\n=== AGGREGATED ranking ({len(contributions)} task-recordings, "
          f"total FOG spans = {sum(c[2] for c in contributions)}) ===")
    print(f"   {'segment':10s} {'#FOG':>6} {'#neg':>6} {'#turn':>6} "
          f"| {'d_task':>7} {'AUC':>5} | {'d_turn':>7} {'AUC':>5}")
    for r in rows:
        print(f"   {r[0]:10s} {r[1]:6d} {r[2]:6d} {r[3]:6d} "
              f"| {r[4]:+7.2f} {r[5]:5.2f} | {r[6]:+7.2f} {r[7]:5.2f}")

    # ---- plot --------------------------------------------------------------
    names = [r[0] for r in rows]
    x = np.arange(len(names))
    w = 0.4
    fig, ax = plt.subplots(figsize=(11, 6))
    ax.bar(x - w / 2, [r[5] for r in rows], w, color="0.6",
           label="FOG vs whole task")
    ax.bar(x + w / 2, [r[7] for r in rows], w, color="C3",
           label="FOG vs turns only")
    for i, r in enumerate(rows):
        ax.text(i - w / 2, r[5] + 0.008, f"{r[5]:.2f}", ha="center",
                fontsize=8, color="0.35")
        ax.text(i + w / 2, r[7] + 0.008, f"{r[7]:.2f}", ha="center",
                fontsize=8, color="C3")
    ax.axhline(0.5, color="k", ls="--", lw=1, label="AUC=0.5 (chance)")
    ax.axhline(0.7, color="green", ls=":", lw=1, label="AUC=0.7 (good)")
    ax.set_xticks(x)
    ax.set_xticklabels(names, fontsize=10)
    ax.set_ylim(0.3, 0.85)
    ax.set_ylabel("AUC  (FI separates FOG from negative; pooled L+R)")
    ax.set_title(f"Aggregated FOG-separability per body segment  "
                 f"({len(contributions)} recordings, "
                 f"{sum(c[2] for c in contributions)} FOG spans pooled; "
                 "L+R sides merged)  —  AUC, rank-based")
    ax.legend(loc="upper right", fontsize=9)
    ax.grid(alpha=0.3, axis="y")
    out_dir = os.path.join(_HERE, "figures")
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, "AGGREGATED_ranking_by_segment.png")
    fig.tight_layout()
    fig.savefig(p, dpi=120)
    plt.close(fig)
    print("saved", p)
    print(f"contributions: {contributions}")


if __name__ == "__main__":
    main()
