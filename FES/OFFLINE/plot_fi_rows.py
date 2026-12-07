"""Freeze Index (FI) of every sensor over the whole test, one sensor per row.

FI = power in the freeze band (3-8 Hz) / power in the locomotor band (0.5-3 Hz)
of the acceleration norm, on a sliding 4 s window (step 0.25 s). A gait freeze
replaces stepping (locomotor band) with a 3-8 Hz trembling-in-place, so FI rises.

This figure is for COMPARISON: rows are ordered shanks -> thighs -> feet ->
pelvis, so the shank (the sensor that separates FOG best) sits at the top next
to the others. Each row shows the FI trace over the full recording with the EAF
activity bands (straight / turn / narrow) and FOG spans (red) overlaid, a blind
threshold line (percentile of non-FOG annotated activity), and -- in the row
label -- the AUC and Cohen's d of FI(FOG) vs FI(non-FOG): how cleanly that
sensor's FI tells freeze from normal activity (1.0 = perfect, 0.5 = useless).

Usage:
    python plot_fi_rows.py FOG002 narrow
    python plot_fi_rows.py FOG006 circuit8 --pct 95
"""
import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import core as C
from config import resolve

GUARD = 2.0        # s, exclude +-this around FOG when sampling the threshold


def _order(names):
    """shanks first, then thighs, then feet, then pelvis/other."""
    rank = {"shin": 0, "thigh": 1, "foot": 2}
    def key(n):
        for k, r in rank.items():
            if k in n.lower():
                return (r, n)
        return (3, n)
    return sorted(names, key=key)


def main(sid, task, pct=95.0, fog_zoom=False):
    cfg = resolve(sid, task)
    if not os.path.exists(cfg["eaf_path"]):
        raise FileNotFoundError(f"EAF needed: {cfg['eaf_path']}")
    annots = C.parse_eaf(cfg["eaf_path"])
    fog = C.fog_spans(annots)
    task_neg = C.task_spans(annots)
    fog_guard = [(a - GUARD, b + GUARD) for a, b in fog]

    fis = C.compute_fi_full(cfg)
    names = _order([n for n in fis if len(fis[n][1])])
    n = len(names)

    # common x-range = span of all FI centres
    t0 = min(fis[n_][0][0] for n_ in names)
    t1 = max(fis[n_][0][-1] for n_ in names)

    # optional crop to a FOG span that EVERY sensor covers (so all rows -- incl.
    # the short WIMU recordings -- actually have data at the freeze)
    XA, XB, zsuf = t0, t1, ""
    if fog_zoom:
        covered = [(a, b) for a, b in fog
                   if all(fis[nm][0][0] <= a and fis[nm][0][-1] >= b for nm in names)]
        if covered:
            a, b = covered[0]
            XA, XB = max(t0, a - 45), min(t1, b + 45)
            zsuf = f"  [zoom on FOG @ {a:.0f}-{b:.0f}s, all sensors covered]"

    fig, axs = plt.subplots(n, 1, figsize=(15, 1.35 * n), sharex=True,
                            squeeze=False)
    axs = axs[:, 0]
    for ax, name in zip(axs, names):
        t, fi = fis[name]
        # blind threshold = pct-percentile of FI on annotated activity minus FOG
        m_norm = C.spans_mask(t, task_neg) & ~C.spans_mask(t, fog_guard)
        thr = np.percentile(fi[m_norm], pct) if m_norm.sum() > 5 else np.nan
        # separability of FOG vs non-FOG
        m_fog = C.spans_mask(t, fog)
        d, auc = C.cohen_d_auc(fi[m_fog], fi[m_norm]) if (m_fog.any()
                  and m_norm.any()) else (0.0, 0.5)

        C.draw_bands(ax, annots, XA, XB)                     # activity + FOG bands
        ax.plot(t, fi, lw=0.7, color="0.15")
        if thr == thr:
            ax.axhline(thr, color="crimson", lw=0.9, ls="--", alpha=0.8)
        is_shank = "shin" in name.lower()
        ax.set_ylabel(name.replace("COM_", "").replace("WIMU_", ""),
                      fontsize=8, rotation=0, ha="right", va="center",
                      fontweight="bold" if is_shank else "normal",
                      color="darkgreen" if is_shank else "black")
        ax.text(0.995, 0.86, f"AUC {auc:.2f}", transform=ax.transAxes,
                ha="right", va="top", fontsize=8,
                color="darkgreen" if auc >= 0.7 else "0.35")
        # flag sensors whose recording ends before a FOG (no data there -> the
        # trace is absent at that red band; not a sensor failure)
        last_fog = max((b for _, b in fog), default=-np.inf)
        if not fog_zoom and len(t) and t[-1] < last_fog:
            ax.text(0.005, 0.55, f"WIMU ends {t[-1]:.0f}s → no data at main FOG",
                    transform=ax.transAxes, ha="left", va="top", fontsize=6.5,
                    color="crimson")
        # Robust y-cap: FI spikes hugely at turns/initiation (shank to ~175),
        # which would flatten the whole trace. Cap at a few x the threshold so
        # the walking baseline, the threshold crossings and the FOG rise are all
        # visible; taller spikes are clipped (they only mean "very high FI").
        fiw = fi[(t >= XA) & (t <= XB)]
        fiw = fiw if len(fiw) else fi
        cap = max(thr * 4 if thr == thr else 0,
                  np.nanpercentile(fiw, 93) * 1.3, 1.0)
        n_clip = int((fiw > cap).sum())
        ax.set_ylim(0, cap)
        if n_clip:
            ax.text(0.005, 0.86, f"↑{n_clip} clipped", transform=ax.transAxes,
                    ha="left", va="top", fontsize=6.5, color="0.5")
        ax.grid(alpha=0.25)
        ax.tick_params(labelsize=7)
    axs[-1].set_xlim(XA, XB)
    axs[-1].set_xlabel("time from recording start (s)", fontsize=9)

    handles = C.legend_patches() + [
        Patch(facecolor="none", edgecolor="crimson", ls="--",
              label=f"blind threshold ({pct:.0f}-pct of non-FOG activity)")]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, -0.005),
               ncol=8, fontsize=7.5)
    fig.suptitle(f"{sid} {task} — Freeze Index per sensor over the whole test "
                 f"(shank in green; AUC = FOG-vs-normal separability, rank-based)"
                 f"{zsuf}", y=0.997, fontsize=11)
    fig.tight_layout(rect=(0, 0.03, 1, 0.98))
    suf = "_fogzoom" if fog_zoom else ""
    p = os.path.join(C.figures_dir(sid), f"{sid}_{task}_fi_rows{suf}.png")
    fig.savefig(p, dpi=120)
    plt.close(fig)

    # ── dedicated zoom on the best shank ────────────────────────────────────
    best = "COM_R_shin" if "COM_R_shin" in fis else names[0]
    t, fi = fis[best]
    m_norm = C.spans_mask(t, task_neg) & ~C.spans_mask(t, fog_guard)
    thr = np.percentile(fi[m_norm], pct) if m_norm.sum() > 5 else np.nan
    m_fog = C.spans_mask(t, fog)
    d, auc = C.cohen_d_auc(fi[m_fog], fi[m_norm]) if (m_fog.any()
              and m_norm.any()) else (0.0, 0.5)
    fig2, ax = plt.subplots(figsize=(15, 3.6))
    C.draw_bands(ax, annots, t0, t1)
    ax.plot(t, fi, lw=0.8, color="0.15")
    if thr == thr:
        ax.axhline(thr, color="crimson", lw=1.0, ls="--",
                   label=f"blind threshold ({pct:.0f}-pct non-FOG)")
    cap = max(thr * 4 if thr == thr else 0, np.nanpercentile(fi, 93) * 1.4, 1.0)
    n_clip = int((fi > cap).sum())
    ax.set_ylim(0, cap)
    ax.set_xlim(t0, t1)
    ax.set_xlabel("time from recording start (s)")
    ax.set_ylabel("Freeze Index")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title(f"{sid} {task} — {best.replace('COM_','')} Freeze Index "
                 f"(FOG-vs-normal AUC {auc:.2f}; {n_clip} spikes clipped at "
                 f"{cap:.0f})", fontsize=11)
    fig2.tight_layout()
    p2 = os.path.join(C.figures_dir(sid), f"{sid}_{task}_fi_shank_zoom.png")
    fig2.savefig(p2, dpi=130)
    plt.close(fig2)
    print("saved", p2)
    # ranked summary to stdout
    print(f"[{sid} {task}] FOG-vs-normal FI separability (AUC), best first:")
    rows = []
    for name in names:
        t, fi = fis[name]
        m_norm = C.spans_mask(t, task_neg) & ~C.spans_mask(t, fog_guard)
        m_fog = C.spans_mask(t, fog)
        if m_fog.any() and m_norm.any():
            d, auc = C.cohen_d_auc(fi[m_fog], fi[m_norm])
            rows.append((auc, d, name))
    for auc, d, name in sorted(rows, reverse=True):
        print(f"    {name:16s} AUC {auc:.2f}  d {d:+.2f}")
    print("saved", p)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("subject")
    ap.add_argument("task")
    ap.add_argument("--pct", type=float, default=95.0)
    a = ap.parse_args()
    main(a.subject, a.task, pct=a.pct)
