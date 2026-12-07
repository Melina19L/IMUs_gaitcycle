"""Per-repetition annotation-free gait detection (HS/TO) on both SHINS, with
EAF activity-band overlay.

Uses the SHIN COMETA sagittal gyro (the validated Salarian signal): one dominant
mid-swing peak per stride flanked by two valleys -> HS = valley after the peak,
TO = valley before it. This beats the foot WIMU gyro (double-peaked, collapses in
turns). COMETA is always present, so this works for every patient with no manual

annotation. See validation/ for the video-validation evidence.

Usage:
    python3 plot_gait.py FOG002 narrow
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


def main(sid, task):
    cfg = resolve(sid, task)
    f, T0 = C.open_session(cfg)
    reps = C.parse_reps(f, T0)
    f.close()
    annots = C.parse_eaf(cfg["eaf_path"]) if os.path.exists(cfg["eaf_path"]) else []

    sides = ["R", "L"]
    gy_full, t_full, fs_s = {}, {}, {}
    for side in sides:
        gy_full[side], t_full[side], fs_s[side] = C.shin_sagittal_gyro(cfg, side)

    nr = max(1, len(reps))
    fig, axs = plt.subplots(nr, len(sides), figsize=(6.5 * len(sides), 2.0 * nr),
                            squeeze=False)
    for ri, (lab, ta, tb) in enumerate(reps):
        for ci, side in enumerate(sides):
            ax = axs[ri][ci]
            C.draw_bands(ax, annots, ta, tb)
            t, gy, fs = t_full[side], gy_full[side], fs_s[side]
            m = (t >= ta) & (t <= tb)
            tr, gr = t[m] - ta, gy[m]
            if len(gr) > 20:
                hs, to, pk = C.detect_shin_gait(gr, tr, fs)
                ax.plot(tr, gr, "0.4", lw=0.6)
                ax.plot(pk, np.interp(pk, tr, gr), "g.", ms=5)
                if len(hs):
                    ax.plot(hs, np.interp(hs, tr, gr), "r^", ms=6)
                if len(to):
                    ax.plot(to, np.interp(to, tr, gr), "bv", ms=6)
            ax.grid(alpha=0.3)
            ax.tick_params(labelsize=6)
            if ri == 0:
                ax.set_title(f"{side} shin sagittal gyro (deg/s)", fontsize=9)
            if ci == 0:
                ax.set_ylabel(lab, fontsize=6.5)
            if ri == nr - 1:
                ax.set_xlabel("time in rep (s)", fontsize=7)
    handles = ([plt.Line2D([], [], color="g", marker=".", ls="", label="mid-swing"),
                plt.Line2D([], [], color="r", marker="^", ls="", label="HS"),
                plt.Line2D([], [], color="b", marker="v", ls="", label="TO")]
               + C.legend_patches())
    fig.legend(handles=handles, loc="upper right", fontsize=8, ncol=8)
    fig.suptitle(f"{sid} {task} - annotation-free gait detection on the shins "
                 "(COMETA sagittal gyro; EAF activity bands)", y=0.998)
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_gait.png")
    fig.tight_layout()
    fig.savefig(p, dpi=110)
    plt.show(fig)
    #plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    a = ap.parse_args()
    main(a.subject, a.task)
