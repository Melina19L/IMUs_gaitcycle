"""Per-repetition bilateral joint angles (knee / hip / ankle) with EAF
activity-band overlay.

Usage:
    python plot_angles.py FOG002 narrow
    python plot_angles.py FOG004 circuit8
"""
import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve


def main(sid, task, detrend="rollmed", use_mag=False, use_vqf=False):
    cfg = resolve(sid, task)
    # Fusion is chosen per subject in config (use_vqf); the --vqf flag forces it on.
    use_vqf = use_vqf or cfg.get("use_vqf", False)
    angles, reps, annots, _, _ = C.compute_angles(cfg, use_mag=use_mag, use_vqf=use_vqf)
    # Only plot reps within the annotated span (the annotator may start after
    # the first walking rep; those pre-annotation reps have no activity bands).
    if annots:
        eaf_lo = min(sa for sa, sb, ti, v in annots)
        eaf_hi = max(sb for sa, sb, ti, v in annots)
        reps = [(l, a, b) for (l, a, b) in reps if b > eaf_lo and a < eaf_hi]
    joints = [j for j in ("knee", "hip", "ankle")
              if ("R", j) in angles or ("L", j) in angles]
    nr = max(1, len(reps))
    fig, axs = plt.subplots(nr, len(joints), figsize=(5 * len(joints), 2.0 * nr),
                            squeeze=False)
    for ri, rep in enumerate(reps or [("full", 0.0, max(t[-1] for t, _ in angles.values()))]):
        lab, ta, tb = rep
        for ci, joint in enumerate(joints):
            ax = axs[ri][ci]
            C.draw_bands(ax, annots, ta, tb)
            for side, col in (("R", "C0"), ("L", "C3")):
                if (side, joint) not in angles:
                    continue
                t, a = angles[(side, joint)]
                m = (t >= ta) & (t <= tb)
                # Baseline removed PER REP (the full trace has minute-long gaps
                # between reps that would warp a global baseline). 'rollmed' =
                # edge-safe rolling median (default); 'drift' = global low-pass.
                if detrend == "rollmed":
                    # knee is unipolar (extends to ~0 each stance) -> subtract
                    # the low envelope so both legs floor at 0. hip/ankle swing
                    # around a neutral -> subtract the rolling median WITHOUT
                    # re-adding the offset, so BOTH legs are centred on 0 and
                    # their ROM is directly comparable (removes the L/R
                    # cross-system offset that is a calibration artefact, not
                    # real asymmetry).
                    pct = 15.0 if joint == "knee" else 50.0
                    trace = C.roll_baseline_detrend(t[m], a[m], pct=pct,
                                                    keep_offset=False)
                elif detrend == "drift":
                    trace = C.remove_drift(t[m], a[m])
                else:
                    trace = a[m]
                ax.plot(t[m] - ta, trace, col, lw=0.9)
            ax.grid(alpha=0.3)
            ax.tick_params(labelsize=6)
            if ri == 0:
                ax.set_title(joint, fontsize=10)
            if ci == 0:
                ax.set_ylabel(f"{lab}\n(deg)", fontsize=6.5)
            if ri == nr - 1:
                ax.set_xlabel("time in rep (s)", fontsize=7)
    handles = ([Patch(color="C0", label="R"), Patch(color="C3", label="L")]
               + C.legend_patches())
    fig.legend(handles=handles, loc="upper right", fontsize=8, ncol=8)
    subtitle = ("raw signal" if detrend == "none" else f"detrend={detrend}")
    subtitle += ("; VQF mag-free fusion" if use_vqf
                 else "; COMETA+mag fusion" if use_mag else "; no-mag fusion")
    fig.suptitle(f"{sid} {task} - joint angles per repetition "
                 f"(EAF activity bands; {subtitle})", y=0.998)
    suffix = "" if detrend == "none" else f"_detrend-{detrend}"
    suffix += "_mag" if use_mag else ""
    suffix += "_vqf" if use_vqf else ""
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_angles{suffix}.png")
    fig.tight_layout()
    fig.savefig(p, dpi=110)
    plt.close(fig)
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    ap.add_argument("--detrend", default="rollmed",
                    choices=("none", "rollmed", "drift"),
                    help="per-rep baseline removal. 'rollmed' (default) = "
                         "edge-safe rolling median: flattens slow wander + turn "
                         "humps, keeps gait cycles + calibrated offset. 'none' = "
                         "raw (keeps real turn posture). 'drift' = global "
                         "low-pass (has filtfilt edge artifacts on finite reps).")
    ap.add_argument("--mag", action="store_true",
                    help="fuse COMETA magnetometer (Earth heading -> no yaw "
                         "drift through turns; fixes hip cross-system)")
    ap.add_argument("--vqf", action="store_true",
                    help="fuse COMETA with VQF 6-DOF mag-free (bias est. + "
                         "adaptive accel rejection). Use on subjects whose knee "
                         "flattens one leg at rep onset (e.g. FOG002/FOG006); "
                         "elsewhere imufusion is better.")
    a = ap.parse_args()
    main(a.subject, a.task, detrend=a.detrend, use_mag=a.mag, use_vqf=a.vqf)
