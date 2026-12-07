"""Validate algorithm-detected HS/TO gait events against video-annotated ground
truth (ELAN .eaf), reproducing the "Fig. 7"-style timeline: matched event pairs
connected by thin lines, misses flagged with X, task-segment bands in the
background (straight walking / turn / narrow corridor / FOG), with any
uncovered time hatched as "excluded (no task)".

This is a from-scratch reconstruction: the original script that produced the
reference figure could not be found in the repo (only its output image
survived). It reuses the building blocks that ARE still in this folder --
``reconstruct_fog_h5.detect_gait`` / ``quat_angular_velocity`` for the
algorithm side, and ``narrow_full_angles.parse_eaf`` / ``band_style`` for the
EAF task bands -- and adds the detected-vs-annotated matching + plotting logic
that was missing.

Usage (once wired to real data, see ``main`` at the bottom):
    python3 validate_gait_events.py FOG002

Standalone self-test with synthetic data (no h5/EAF needed):
    python3 validate_gait_events.py --demo
"""
import os
import sys
import xml.etree.ElementTree as ET
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# annotation value -> (band color, alpha, legend label). Same convention as
# narrow_full_angles.BAND_STYLE; kept local so this file has no hard
# dependency on that module for the demo / matching logic.
BAND_STYLE = [
    ("fog", "red", 0.40, "FOG"),
    ("straight walking", "green", 0.22, "straight walking"),
    ("turn - left", "orange", 0.32, "turn left"),
    ("turn - right", "gold", 0.34, "turn right"),
    ("narrow corridor", "lightblue", 0.30, "narrow corridor"),
]


def parse_eaf(path):
    """Return [(start_s, end_s, tier, value)] from an ELAN .eaf file."""
    root = ET.parse(path).getroot()
    ts = {s.get("TIME_SLOT_ID"): int(s.get("TIME_VALUE"))
          for s in root.iter("TIME_SLOT") if s.get("TIME_VALUE") is not None}
    out = []
    for tier in root.iter("TIER"):
        tid = tier.get("TIER_ID")
        for aa in tier.iter("ALIGNABLE_ANNOTATION"):
            v = (aa.find("ANNOTATION_VALUE").text or "").strip()
            a, b = ts.get(aa.get("TIME_SLOT_REF1")), ts.get(aa.get("TIME_SLOT_REF2"))
            if a is not None and b is not None:
                out.append((a / 1000.0, b / 1000.0, tid, v))
    return out


def list_eaf_tiers(path):
    """Print every tier id + a couple of example annotations. Run this first
    on a real .eaf to find the exact tier name used for the manual HS/TO
    video annotation -- it's very unlikely to be called exactly 'HS'/'TO'."""
    annots = parse_eaf(path)
    tiers = {}
    for a, b, tier, val in annots:
        tiers.setdefault(tier, []).append(val)
    for tier, vals in tiers.items():
        sample = ", ".join(sorted(set(vals))[:6])
        print(f"  tier={tier!r:25s} n={len(vals):4d}  values~=[{sample}]")
    return tiers


def band_style(tier, value):
    s = (tier + " " + value).lower()
    for key, col, alpha, lab in BAND_STYLE:
        if key in s:
            return col, alpha, lab
    return None, 0.0, None


def match_events(detected_t, annotated_t, tol=0.5):
    """Greedy nearest-neighbour matching between two 1-D time arrays.

    Returns:
        matched   -- list of (t_detected, t_annotated) pairs, |Δ| <= tol
        missed    -- annotated times with no detected match within tol
                     (what Fig.7's "X" markers show: the algorithm missed
                     a real, video-confirmed event)
        extra     -- detected times with no annotated match within tol
                     (algorithm false positives, not shown in the reference
                     figure but useful to know)
    """
    detected_t = np.asarray(sorted(detected_t), dtype=float)
    annotated_t = np.asarray(sorted(annotated_t), dtype=float)
    used_det = np.zeros(len(detected_t), dtype=bool)
    matched, missed = [], []
    for ta in annotated_t:
        if len(detected_t):
            d = np.abs(detected_t - ta)
            d[used_det] = np.inf
            j = int(np.argmin(d)) if len(d) else -1
        else:
            j = -1
        if j >= 0 and d[j] <= tol:
            used_det[j] = True
            matched.append((detected_t[j], ta))
        else:
            missed.append(ta)
    extra = detected_t[~used_det].tolist()
    return matched, missed, extra


def plot_validation_timeline(t_range, task_annots, detected, annotated,
                             tol=0.5, title="", out_path=None):
    """Reproduce the Fig.7-style validation timeline.

    Parameters
    ----------
    t_range : (t0, t1)
        Full plotted time window, in the same clock as everything else
        (seconds from video start).
    task_annots : [(start_s, end_s, tier, value), ...]
        EAF task-segment annotations (straight walking / turn / narrow
        corridor / fog), as returned by ``parse_eaf``. Time not covered by
        any of these is drawn hatched ("excluded (no task)").
    detected : {"hs": array_s, "to": array_s}
        Algorithm-detected event times (e.g. from ``reconstruct_fog_h5.
        detect_gait``'s ``t_hs`` / ``t_to``).
    annotated : {"hs": array_s, "to": array_s}
        Ground-truth (video-annotated) event times for the same events.
    tol : float
        Matching tolerance in seconds (default 0.5, matches the reference
        figure's legend "matched (|Δ|<0.5 s)").
    """
    t0, t1 = t_range
    fig, ax = plt.subplots(figsize=(16, 3.2))

    # ── task-segment bands, with uncovered spans hatched "excluded" ──
    covered = []
    for sa, sb, tier, val in task_annots:
        sa, sb = max(sa, t0), min(sb, t1)
        if sb <= sa:
            continue
        col, alpha, _ = band_style(tier, val)
        if col:
            ax.axvspan(sa, sb, color=col, alpha=alpha, lw=0)
            covered.append((sa, sb))
    covered.sort()
    cursor = t0
    for sa, sb in covered:
        if sa > cursor:
            ax.axvspan(cursor, sa, facecolor="0.85", hatch="//", edgecolor="0.6", lw=0)
        cursor = max(cursor, sb)
    if cursor < t1:
        ax.axvspan(cursor, t1, facecolor="0.85", hatch="//", edgecolor="0.6", lw=0)

    # ── two event rows: detected (top), annotated (bottom) ──
    y_det, y_ann = 0.68, 0.32
    tick_h = 0.16

    def draw_row(y0, hs_t, to_t):
        for t in hs_t:
            ax.plot([t, t], [y0, y0 + tick_h], color="crimson", lw=1.6)
        for t in to_t:
            ax.plot([t, t], [y0, y0 - tick_h], color="steelblue", lw=1.6)

    draw_row(y_det, detected.get("hs", []), detected.get("to", []))
    draw_row(y_ann, annotated.get("hs", []), annotated.get("to", []))
    ax.axhline(y_det, color="0.5", lw=0.6)
    ax.axhline(y_ann, color="0.5", lw=0.6)

    # ── matched connecting lines + missed-event X markers, per event type ──
    for etype in ("hs", "to"):
        matched, missed, extra = match_events(
            detected.get(etype, []), annotated.get(etype, []), tol=tol)
        for td, ta in matched:
            ax.plot([td, ta], [y_det, y_ann], color="0.55", lw=0.6, zorder=1)
        for ta in missed:
            ax.plot(ta, (y_det + y_ann) / 2, "x", color="navy", ms=10, mew=2, zorder=3)
        n_ann = len(annotated.get(etype, []))
        n_match = len(matched)
        print(f"  {etype.upper()}: {n_match}/{n_ann} matched "
              f"(|Δ|<={tol}s), {len(missed)} missed, {len(extra)} extra detections")

    ax.set_xlim(t0, t1)
    ax.set_ylim(0, 1)
    ax.set_yticks([])
    ax.set_xlabel(f"time from video start (s)  --  {title}")

    handles = [
        Patch(facecolor="0.85", hatch="//", edgecolor="0.6", label="excluded (no task)"),
        plt.Line2D([], [], color="crimson", lw=1.6, label="HS (heel-strike, up-tick)"),
        plt.Line2D([], [], color="steelblue", lw=1.6, label="TO (toe-off, down-tick)"),
        plt.Line2D([], [], color="0.55", lw=0.6, label=f"matched (|Δ|<{tol} s)"),
        plt.Line2D([], [], color="navy", marker="x", ls="", mew=2, ms=8, label="missed"),
    ] + [Patch(facecolor=c, alpha=al, label=lb) for _, c, al, lb in BAND_STYLE]
    ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.28),
              ncol=4, fontsize=8, frameon=False)
    fig.tight_layout()
    if out_path:
        fig.savefig(out_path, dpi=130, bbox_inches="tight")
        print("saved", out_path)
    plt.close(fig)
    return fig


# ─────────────────────────────────────────────────────────────────────────
# Wiring for real data. Reuses the same local data folder already set up for
# FES/OFFLINE/config.py (and now narrow_full_angles.py / reconstruct_fog_h5.py
# in this folder too), instead of a third separate copy.
ROOT = "/Users/melinalasfargues/Desktop/GitHub/IMUs_gaitcycle/FES/OFFLINE/Group_FOG/"
EAF_ROOT = "/Users/melinalasfargues/Desktop/GitHub/IMUs_gaitcycle/FES/OFFLINE/File di Daniel Leal - "

# Ground-truth tier, confirmed from a real FOG002 .eaf via list_eaf_tiers():
# there is no separate "HS"/"TO" tier. Instead a single "Gait cycle" tier has
# one interval per left-foot swing phase: interval START = toe-off (TO),
# interval END = heel-strike (HS). "Task" (+ "FOG") tiers give the band
# shading. Left foot only -- this .eaf does not annotate the right foot.
GT_TIER = "Gait cycle"
BAND_TIERS = ("Task", "FOG")


def main(sid, wimu_dev="dev2", tol=0.5, window_pad=1.0):
    """wimu_dev: WIMU device id for the LEFT foot (SUBJ[sid]['wimu']['L_foot']
    in narrow_full_angles.py -- 'dev2' for FOG002)."""
    import h5py
    import reconstruct_fog_h5 as R
    from narrow_full_angles import EAF_PATH

    h5_path = ROOT + f"{sid}/MAPP/Narrow Corridor_1/recording_data.h5"
    f = h5py.File(h5_path, "r")
    T0 = float(f["Cameras/camera_2/frames"][0]["timestamp"])
    tf = f["WIMU/WIMU_MK3/timestamps_" + wimu_dev][:] - T0
    qf = f["WIMU/WIMU_MK3/data_" + wimu_dev][:, 4:8]
    f.close()

    gy = R.quat_angular_velocity(qf, tf)
    gy = gy[:, int(np.argmax(gy.std(axis=0)))]
    fs = 1.0 / np.median(np.diff(tf))
    g = R.detect_gait(gy, tf, fs)

    all_annots = parse_eaf(EAF_PATH[sid])
    task_annots = [a for a in all_annots if a[2] in BAND_TIERS]
    gc = sorted([a for a in all_annots if a[2] == GT_TIER], key=lambda x: x[0])
    if not gc:
        print(f"[{sid}] no '{GT_TIER}' tier found; tiers present:")
        list_eaf_tiers(EAF_PATH[sid])
        raise SystemExit(1)
    annotated = {"hs": np.array([b for a, b, _, _ in gc]),
                "to": np.array([a for a, b, _, _ in gc])}

    # plot exactly from the first to the last annotation, not per-repetition
    t0 = min(a for a, b, _, _ in gc)
    t1 = max(b for a, b, _, _ in gc)
    # restrict detected events to the same window (+ small pad) so the
    # match/miss/extra counts are apples-to-apples with the annotated set,
    # not diluted by the other ~950s of the recording outside this window
    det_hs = g["t_hs"][(g["t_hs"] >= t0 - window_pad) & (g["t_hs"] <= t1 + window_pad)]
    det_to = g["t_to"][(g["t_to"] >= t0 - window_pad) & (g["t_to"] <= t1 + window_pad)]
    detected = {"hs": det_hs, "to": det_to}

    out = os.path.join(_HERE, f"{sid.lower()}_narrow_gait_validation.png")
    plot_validation_timeline(
        (t0, t1), task_annots, detected, annotated, tol=tol,
        title=f"{sid} Narrow Corridor -- Left foot HS/TO: IMU vs video annotation",
        out_path=out)


def demo():
    """Synthetic self-test -- no h5/EAF required. Confirms the matching +
    plotting logic runs and looks like the reference figure."""
    rng = np.random.default_rng(0)
    t0, t1 = 15.0, 58.0
    stride = 1.35
    n = int((t1 - 20) / stride)
    hs_true = 20 + np.arange(n) * stride + rng.normal(0, 0.03, n)
    to_true = hs_true - 0.42 + rng.normal(0, 0.03, n)

    # detected = ground truth + small jitter, all HS found, 2 TO missed
    hs_det = hs_true + rng.normal(0, 0.04, n)
    drop = {8, 17}
    to_det = np.array([t for i, t in enumerate(to_true) if i not in drop])
    to_det = to_det + rng.normal(0, 0.05, len(to_det))

    detected = {"hs": hs_det, "to": to_det}
    annotated = {"hs": hs_true, "to": to_true}

    task_annots = [
        (17.0, 26.5, "task", "straight walking"),
        (29.5, 40.0, "task", "turn - left"),
        (40.0, 49.0, "task", "narrow corridor"),
        (49.0, 52.5, "task", "turn - right"),
    ]
    out = os.path.join(_HERE, "demo_gait_validation.png")
    plot_validation_timeline((t0, t1), task_annots, detected, annotated,
                             tol=0.5, title="DEMO (synthetic data)", out_path=out)


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo()
    else:
        if len(sys.argv) < 2:
            print(__doc__)
            sys.exit(1)
        main(sys.argv[1])
