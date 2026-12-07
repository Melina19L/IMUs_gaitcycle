"""Per-sensor FOG separability bar plot.

Cohen's d of the Freeze Index between FOG and two EAF-derived negatives:
  * whole task (= all annotated activity except FOG)
  * turns only (annotations containing 'turn')
AUC labelled on each bar. Sensors sorted by d-vs-turn (the meaningful contrast,
since FOG often happens during turns -- a sensor that only beats walking but
not turning will produce turn false positives).

Usage:
    python plot_ranking.py FOG002 narrow
"""
import argparse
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
from config import resolve

FOG_GUARD = 2.0       # s, exclude ±this around FOG from the negatives


def main(sid, task):
    cfg = resolve(sid, task)
    if not os.path.exists(cfg["eaf_path"]):
        raise FileNotFoundError(f"EAF needed for ranking: {cfg['eaf_path']}")
    annots = C.parse_eaf(cfg["eaf_path"])
    fog = C.fog_spans(annots)
    turn = C.turn_spans(annots)
    task_neg = C.task_spans(annots)
    guard = [(a - FOG_GUARD, b + FOG_GUARD) for a, b in fog]
    print(f"[{sid} {task}] FOG={len(fog)} task={len(task_neg)} turn={len(turn)}")

    fis = C.compute_fi_full(cfg)
    rows = []
    for name, (t, fi) in fis.items():
        if not len(fi):
            continue
        m_guard = C.spans_mask(t, guard)
        m_fog = C.spans_mask(t, fog)
        m_task = C.spans_mask(t, task_neg) & ~m_guard
        m_turn = C.spans_mask(t, turn) & ~m_guard
        d_t, auc_t = C.cohen_d_auc(fi[m_fog], fi[m_task])
        d_u, auc_u = C.cohen_d_auc(fi[m_fog], fi[m_turn])
        rows.append((name, d_t, auc_t, d_u, auc_u))
    rows.sort(key=lambda r: r[4], reverse=True)       # sort by AUC vs turns

    print(f"   {'sensor':16s} {'d_task':>7} {'AUC':>5} | {'d_turn':>7} {'AUC':>5}")
    for n, dt, at, du, au in rows:
        print(f"   {n:16s} {dt:+7.2f} {at:5.2f} | {du:+7.2f} {au:5.2f}")

    names = [r[0] for r in rows]
    x = np.arange(len(names))
    w = 0.4
    fig, ax = plt.subplots(figsize=(13, 6))
    # Bars = AUC (rank-based separability), robust to FI spikes. Grey = FOG vs the
    # whole task, red = FOG vs turns only (the harder contrast: turns also raise FI).
    ax.bar(x - w / 2, [r[2] for r in rows], w, color="0.6", label="FOG vs whole task")
    ax.bar(x + w / 2, [r[4] for r in rows], w, color="C3", label="FOG vs turns only")
    for i, r in enumerate(rows):
        ax.text(i - w / 2, r[2] + 0.008, f"{r[2]:.2f}", ha="center",
                fontsize=6, color="0.35")
        ax.text(i + w / 2, r[4] + 0.008, f"{r[4]:.2f}", ha="center",
                fontsize=6, color="C3")
    ax.axhline(0.5, color="k", ls="--", lw=1, label="AUC=0.5 (chance)")
    ax.axhline(0.7, color="green", ls=":", lw=1, label="AUC=0.7 (good)")
    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=60, ha="right", fontsize=8)
    ax.set_ylim(0.3, 1.0)
    ax.set_ylabel("AUC  (FI separates FOG from negative)")
    ax.set_title(f"{sid} {task} - FOG separability per sensor "
                 "(EAF; AUC, rank-based)")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(alpha=0.3, axis="y")
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_ranking.png")
    fig.tight_layout()
    fig.savefig(p, dpi=110)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
