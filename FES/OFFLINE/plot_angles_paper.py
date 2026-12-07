"""Publication-style version of plot_angles.py: ONE repetition, one row of
3 panels (knee / hip / ankle), cleaned-up axes/legend/colors for a report or
paper figure instead of the full per-repetition grid.

Usage:
    python plot_angles_paper.py FOG002 circuit8            # first annotated rep
    python plot_angles_paper.py FOG002 circuit8 --rep 2     # 3rd annotated rep
    python plot_angles_paper.py FOG002 circuit8 --rep 2 --vqf --detrend rollmed
    python plot_angles_paper.py FOG002 circuit8 --list      # print rep indices/labels, exit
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

# Okabe-Ito colorblind-safe palette (used throughout: blue = R, vermillion = L)
COL_R = "#0072B2"
COL_L = "#D55E00"

# Background event bands: one cohesive family of maroon/brown shades instead
# of core.py's mixed rainbow palette, spaced with a wide lightness range
# (pale cream -> near-black maroon) so adjacent task types stay easy to tell
# apart even within one hue family. FOG is deliberately NOT in this list, so
# it's simply never drawn (see band_style_paper / main below).
PAPER_BAND_STYLE = [
    ("straight walking", "#F4E3D3", 0.65, "straight walking"),
    ("turn - left", "#E0A97E", 0.50, "turn left"),
    ("turn - right", "#B9673F", 0.50, "turn right"),
    ("narrow corridor", "#7A3B2E", 0.50, "narrow corridor"),
    ("obstacle", "#5C2A22", 0.40, "obstacle"),
    ("stop", "#3D1B16", 0.40, "stop"),
]


def band_style_paper(tier, value):
    s = (tier + " " + value).lower()
    for key, col, alpha, lab in PAPER_BAND_STYLE:
        if key in s:
            return col, alpha, lab
    return None, 0.0, None

plt.rcParams.update({
    "font.family": "Arial",
    "font.sans-serif": ["Arial"],
    "font.size": 8,
    "axes.titlesize": 9,
    "axes.labelsize": 8,
    "xtick.labelsize": 6,
    "ytick.labelsize": 6,
    "legend.fontsize": 7,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.linewidth": 0.8,
    "axes.edgecolor": "0.3",
    "grid.color": "0.88",
    "grid.linewidth": 0.6,
    "svg.fonttype": "none",
    "pdf.fonttype": 42,   # TrueType, not Type-3 -- keeps text as real, editable
                          # text objects when the PDF is opened/placed in Illustrator
})


def _annotated_reps(cfg, annots, reps):
    """Same filtering as plot_angles.py: only reps overlapping the annotated span."""
    if not annots:
        return reps
    eaf_lo = min(sa for sa, sb, ti, v in annots)
    eaf_hi = max(sb for sa, sb, ti, v in annots)
    return [(l, a, b) for (l, a, b) in reps if b > eaf_lo and a < eaf_hi]


def main(sid, task, rep_index=0, detrend="rollmed", use_mag=False, use_vqf=False):
    cfg = resolve(sid, task)
    use_vqf = use_vqf or cfg.get("use_vqf", False)
    angles, reps, annots, _, _ = C.compute_angles(cfg, use_mag=use_mag, use_vqf=use_vqf)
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

    joints = [j for j in ("knee", "hip", "ankle")
              if ("R", j) in angles or ("L", j) in angles]
    fig, axs = plt.subplots(1, len(joints), figsize=(3.6 * len(joints), 3.0))
    if len(joints) == 1:
        axs = [axs]

    bands_used = set()
    for ci, joint in enumerate(joints):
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
        for side, col in (("R", COL_R), ("L", COL_L)):
            if (side, joint) not in angles:
                continue
            t, a = angles[(side, joint)]
            m = (t >= ta) & (t <= tb)
            if detrend == "rollmed":
                pct = 15.0 if joint == "knee" else 50.0
                trace = C.roll_baseline_detrend(t[m], a[m], pct=pct, keep_offset=False)
            elif detrend == "drift":
                trace = C.remove_drift(t[m], a[m])
            else:
                trace = a[m]
            ax.plot(t[m] - ta, trace, color=col, lw=0.6, solid_capstyle="round",
                    label=side)
        ax.set_title(joint.capitalize())
        ax.set_xlabel("Time in repetition (s)")
        if ci == 0:
            ax.set_ylabel("Joint angle (deg)")
        ax.margins(x=0.01)
        ax.tick_params(direction="out", length=3)
        ax.grid(True, axis="y", color="0.88", linewidth=0.6)

    # Reserve fixed top/bottom margins in FIGURE coordinates so the title
    # block and the legend row never collide with the axes/xlabels, no
    # matter how many joints are plotted.
    fig.subplots_adjust(top=0.78, bottom=0.30, wspace=0.32)

    side_handles = [plt.Line2D([], [], color=COL_R, lw=1.6, label="Right"),
                    plt.Line2D([], [], color=COL_L, lw=1.6, label="Left")]
    band_handles = [Patch(facecolor=c, alpha=al, label=lb)
                    for c, al, lb in sorted(bands_used, key=lambda x: x[2] or "")]
    fig.legend(handles=side_handles + band_handles, loc="lower center",
              bbox_to_anchor=(0.5, 0.02), ncol=min(6, len(side_handles) + len(band_handles)),
              frameon=False)

    subtitle = "raw" if detrend == "none" else f"detrend: {detrend}"
    subtitle += " · VQF fusion" if use_vqf else " · COMETA+mag fusion" if use_mag else " · mag-free fusion"
    fig.suptitle(f"{sid} — {task} — {lab}", y=0.97, fontsize=12, fontweight="bold")
    fig.text(0.5, 0.865, subtitle, ha="center", fontsize=8.5, color="0.4")

    suffix = "" if detrend == "none" else f"_detrend-{detrend}"
    suffix += "_mag" if use_mag else ""
    suffix += "_vqf" if use_vqf else ""
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_rep{rep_index}_angles_paper{suffix}.pdf")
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
    ap.add_argument("--detrend", default="rollmed", choices=("none", "rollmed", "drift"))
    ap.add_argument("--mag", action="store_true")
    ap.add_argument("--vqf", action="store_true")
    a = ap.parse_args()

    if a.list:
        cfg = resolve(a.subject, a.task)
        angles, reps, annots, _, _ = C.compute_angles(cfg, use_mag=a.mag,
                                                       use_vqf=a.vqf or cfg.get("use_vqf", False))
        for i, (lab, ta, tb) in enumerate(_annotated_reps(cfg, annots, reps)):
            print(f"  [{i}] {lab}: {ta:.1f}s - {tb:.1f}s")
        sys.exit(0)

    main(a.subject, a.task, rep_index=a.rep, detrend=a.detrend, use_mag=a.mag, use_vqf=a.vqf)
