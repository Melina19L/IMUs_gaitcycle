"""Publication-style gait-cycle detection plot: ONE repetition, one row of
2 panels (Right shank / Left shank), sagittal angular velocity with detected
HS (heel-strike) / TO (toe-off) events marked on the trace. Same visual
language as plot_angles_paper.py (Arial, small ticks/labels, thin lines,
muted maroon task bands, PDF output) -- imports its style/palette so both
figures match if placed side by side in Illustrator.

Uses the shank COMETA gyro (core.shin_sagittal_gyro/detect_shin_gait) rather
than the foot WIMU method (core.foot_gyro_y/detect_gait): core.py's own
docstring notes the shank signal is "the clean Salarian signal for HS/TO...
far better than the foot WIMU which is double-peaked/noisy and collapses in
turns" -- confirmed here, the foot-WIMU trace was too spiky to read cleanly.

Usage:
    python plot_gait_paper.py FOG002 narrow --list      # rep indices/labels
    python plot_gait_paper.py FOG002 narrow --rep 0
"""
import argparse
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve
# Importing this also applies its plt.rcParams (Arial, tick/label sizes, thin
# spines, etc.) so this figure matches plot_angles_paper.py's look exactly.
from plot_angles_paper import band_style_paper, _annotated_reps

HS_COLOR = "#B23A48"     # muted crimson, same convention as validate_gait_events.py
TO_COLOR = "#3E6E8E"     # muted steel blue, same convention
TRACE_COLOR = "0.25"     # neutral near-black so HS/TO markers stand out


def _load_reps_annots(cfg):
    """reps + EAF annots only (gait detection reads COMETA directly via
    core.shin_sagittal_gyro, not through core.compute_angles)."""
    f, T0 = C.open_session(cfg)
    reps = C.parse_reps(f, T0)
    f.close()
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []
    return reps, annots


def main(sid, task, rep_index=0):
    cfg = resolve(sid, task)
    reps, annots = _load_reps_annots(cfg)
    reps = _annotated_reps(cfg, annots, reps)
    if not reps:
        print(f"[{sid}/{task}] no annotated repetitions found")
        raise SystemExit(1)
    if rep_index >= len(reps):
        print(f"[{sid}/{task}] only {len(reps)} annotated repetitions "
              f"(0..{len(reps)-1}); got --rep {rep_index}")
        raise SystemExit(1)
    lab, ta, tb = reps[rep_index]
    print(f"[{sid}/{task}] rep {rep_index} = {lab!r}: {ta:.1f}s - {tb:.1f}s")

    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0))
    bands_used = set()
    for ci, (side, leg_label) in enumerate((("R", "Right shank"), ("L", "Left shank"))):
        ax = axs[ci]
        for sa, sb, ti, v in annots:
            if sb < ta or sa > tb:
                continue
            col, alpha, key_lab = band_style_paper(ti, v)
            if col is None:
                continue
            ax.axvspan(max(sa, ta) - ta, min(sb, tb) - ta, facecolor=col, alpha=alpha,
                      edgecolor="white", linewidth=0.7)
            bands_used.add((col, alpha, key_lab))

        gy, t, fs = C.shin_sagittal_gyro(cfg, side)
        hs, to, _ = C.detect_shin_gait(gy, t, fs)
        m = (t >= ta) & (t <= tb)
        t_w, gy_w = t[m], gy[m]
        tr = t_w - ta
        ax.plot(tr, gy_w, color=TRACE_COLOR, lw=0.5)
        hs_w = hs[(hs >= ta) & (hs <= tb)]
        to_w = to[(to >= ta) & (to <= tb)]
        if len(hs_w):
            ax.plot(hs_w - ta, np.interp(hs_w, t, gy), "^", color=HS_COLOR, ms=4, mew=0)
        if len(to_w):
            ax.plot(to_w - ta, np.interp(to_w, t, gy), "v", color=TO_COLOR, ms=4, mew=0)

        ax.set_title(leg_label)
        ax.set_xlabel("Time in repetition (s)")
        if ci == 0:
            ax.set_ylabel("Angular velocity (deg/s)")
        ax.margins(x=0.01)
        ax.tick_params(direction="out", length=3)
        ax.grid(True, axis="y", color="0.88", linewidth=0.6)

    fig.subplots_adjust(top=0.78, bottom=0.30, wspace=0.28)

    event_handles = [
        plt.Line2D([], [], color=HS_COLOR, marker="^", ls="", ms=5, label="HS (heel-strike)"),
        plt.Line2D([], [], color=TO_COLOR, marker="v", ls="", ms=5, label="TO (toe-off)"),
    ]
    band_handles = [Patch(facecolor=c, alpha=al, label=lb)
                    for c, al, lb in sorted(bands_used, key=lambda x: x[2] or "")]
    fig.legend(handles=event_handles + band_handles, loc="lower center",
              bbox_to_anchor=(0.5, 0.02), ncol=min(6, len(event_handles) + len(band_handles)),
              frameon=False)

    fig.suptitle(f"{sid} — {task} — {lab}", y=0.97, fontsize=12, fontweight="bold")
    fig.text(0.5, 0.865, "Shank sagittal angular velocity · HS/TO detection",
             ha="center", fontsize=8.5, color="0.4")

    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_rep{rep_index}_gait_paper.pdf")
    fig.savefig(p)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    ap.add_argument("--rep", type=int, default=0,
                    help="index into the ANNOTATED repetitions (0 = first); "
                         "use --list to see indices/labels first")
    ap.add_argument("--list", action="store_true",
                    help="print available rep indices/labels for this subject+task, then exit")
    a = ap.parse_args()

    if a.list:
        cfg = resolve(a.subject, a.task)
        reps, annots = _load_reps_annots(cfg)
        for i, (lab, ta, tb) in enumerate(_annotated_reps(cfg, annots, reps)):
            print(f"  [{i}] {lab}: {ta:.1f}s - {tb:.1f}s")
        sys.exit(0)

    main(a.subject, a.task, rep_index=a.rep)
