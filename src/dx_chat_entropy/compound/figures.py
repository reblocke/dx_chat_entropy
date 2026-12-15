"""Plot model-implied contrasts from the same tables used for reporting."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

_CASES = {"C": ("Carter", "#08756F"), "T": ("Torres", "#335D99"), "S": ("Sperle", "#A6510D")}
_ORDERS = {
    "serial_vs_joint_12": "Serial vs joint, 1 then 2",
    "serial_vs_joint_21": "Serial vs joint, 2 then 1",
    "serial_order": "Order in serial prompts",
    "joint_order": "Order in joint prompts",
}
_CHECKS = {
    "duplicate_Y_after_X": "Hypertension after HTN",
    "duplicate_X_after_Y": "HTN after hypertension",
    "location_after_pressure": "Location after pressure",
    "pressure_after_location": "Pressure after location",
}
_INK = "#172E42"


def _by_size(frame):
    for case in _CASES:
        sub = frame[frame["case"] == case]
        for size, group in sub.groupby("size", sort=True):
            yield case, str(size), group


def _presentation(frame):
    for case in _CASES:
        sub = frame[frame["case"] == case]
        for key, name in _ORDERS.items():
            yield case, name, sub[sub["comparison"] == key]
    for key, name in _CHECKS.items():
        yield "C", name, frame[frame["comparison"] == key]


def _panel(ax, rows, metric, heading, signed, serial):
    from matplotlib.ticker import MaxNLocator

    series = [row[2][metric].dropna().to_numpy(dtype=float) for row in rows]
    limit = max(0.05, np.max(np.abs(np.concatenate(series)), initial=0)) * 1.09
    ax.set_xlim(-limit if signed else -limit * 0.05, limit)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.set_yticks([])
    ax.spines[:].set_visible(False)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
    ax.tick_params(axis="x", labelsize=8, colors=_INK, length=0)
    ax.grid(axis="x", color="#E3E8EC", linewidth=0.6)
    ax.axvline(0, color="#7B8995", linewidth=0.8)
    ax.set_title(heading, loc="left", color=_INK, pad=10, size=9, weight="bold")
    transform = ax.get_yaxis_transform()
    for i, ((case, _, group), values) in enumerate(zip(rows, series, strict=True)):
        _, color = _CASES[case]
        if i and case != rows[i - 1][0]:
            ax.axhline(i - 0.5, color="#B8C6CD", linewidth=0.7)
        n = len(values)
        ax.text(1.02, i, f"{n}/{len(group)}", transform=transform, size=7, color=_INK, va="center")
        if n == 0:
            ax.text(
                0.5,
                i,
                "Missing",
                ha="center",
                va="center",
                transform=transform,
                fontsize=8,
                color="#647584",
                backgroundcolor="white",
            )
            continue
        # The vertical offset separates overlapping points. It carries no information.
        offsets = (
            np.random.default_rng(i).permutation(np.linspace(-0.24, 0.24, n)) if n > 1 else [0]
        )
        ax.scatter(
            values, i + np.asarray(offsets), s=13, color=color, alpha=0.62, linewidths=0, zorder=3
        )
        center = np.mean(values) if serial else np.median(values)
        ax.scatter(
            center, i, marker="D", s=23, color=_INK, edgecolor="white", linewidth=0.65, zorder=4
        )


def _draw(out, name, label, title, rows, panels, note, *, serial=False):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    rows = list(rows)
    height = 1.95 + len(rows) * 0.25
    fig = Figure(figsize=(8.2, height), facecolor="white")
    FigureCanvasAgg(fig)
    axes = fig.subplots(1, len(panels))
    fig.subplots_adjust(
        left=0.36 if serial else 0.19,
        right=0.935,
        wspace=0.37,
        bottom=0.97 / height,
        top=1 - 0.98 / height,
    )
    fig.text(
        0.025,
        1 - 0.16 / height,
        label,
        size=8,
        weight="bold",
        color=_INK,
        va="center",
        bbox={"facecolor": "#E8F1F3", "edgecolor": "none", "pad": 3},
    )
    fig.text(0.025, 1 - 0.46 / height, title, size=13, weight="bold", color=_INK, va="center")
    for ax, (metric, heading, signed) in zip(axes, panels, strict=True):
        _panel(ax, rows, metric, heading, signed, serial)
    for x, heading in [(0.025, "Case"), (0.112, "Comparison" if serial else "Size")]:
        fig.text(x, 1 - 0.83 / height, heading, size=9, weight="bold", color=_INK)
    for i, (case, description, _) in enumerate(rows):
        y = 1 - (0.98 + (i + 0.5) * 0.25) / height
        if i == 0 or rows[i - 1][0] != case:
            text, color = _CASES[case]
            fig.text(0.025, y, text, color=color, va="center", weight="bold", size=8.5)
        fig.text(0.112, y, description, color=_INK, va="center", size=8)
    fig.text(0.025, 0.14 / height, note, size=8, color=_INK, linespacing=1.42, va="bottom")
    for suffix in ("pdf", "png"):
        fig.savefig(out / f"{name}.{suffix}", dpi=320, bbox_inches="tight", pad_inches=0.12)
    fig.clear()


def render_figures(tables: dict[str, pd.DataFrame], out: Path, *, label: str) -> None:
    """Write vector and high-resolution plots. Keep matplotlib optional for analysis."""
    from matplotlib import rc_context

    out.mkdir(parents=True, exist_ok=True)
    edges = tables["edges"]
    edges = edges[edges["include"]].copy()
    edges.loc[~edges["complete"], ["mean_r", "abs_mean_r"]] = np.nan
    with rc_context({"font.family": "DejaVu Sans", "pdf.fonttype": 42, "text.parse_math": False}):
        _draw(
            out,
            "fig1_conditional_lr",
            label,
            "How much does prior evidence change a finding’s likelihood ratio?",
            _by_size(edges),
            [
                ("mean_r", "Signed log₂ (conditional LR / marginal LR)", True),
                ("abs_mean_r", "Absolute log₂ difference", False),
            ],
            "Dots show mean log ratios across blocks. Diamonds show medians. Counts give "
            "complete contrasts / planned.\n"
            "Each pair counts once. One log₂ unit means a twofold difference. "
            "Size counts varying findings, including the last.\n"
            "Contrasts are ischemic vs musculoskeletal, diabetes vs vascular disease, "
            "and uterine malignancy vs perimenopause.",
        )
        _draw(
            out,
            "fig2_posterior",
            label,
            "How far does the joint assessment depart from naïve Bayes?",
            _by_size(tables["sets"]),
            [
                ("mean_tv", "Total variation", False),
                ("mean_dh_gap", "ΔH difference (bits)", True),
                ("mean_kl_gap", "KL difference (bits)", True),
            ],
            "Dots show feature sets averaged over available blocks. Diamonds show medians. "
            "Counts give usable sets / planned.\n"
            "ΔH measures entropy reduction. KL measures divergence from baseline. "
            "Each difference is joint minus naïve Bayes.\n"
            "Total variation measures how much probability mass shifts. "
            "Sperle’s size excludes the fixed weight loss history.",
        )
        _draw(
            out,
            "fig3_presentation",
            label,
            "Does the same evidence yield the same final probabilities?",
            _presentation(tables["controls_by_block"]),
            [("delta", "Log₂ odds difference", True), ("tv", "Total variation", False)],
            "Dots show blocks. Diamonds show means. Counts give usable blocks / planned. "
            "Order contrasts subtract 2 then 1 from 1 then 2.\n"
            "Serial minus joint compares matching orders. The final four rows show "
            "the change when adding the first named detail.\n"
            "The pairs are exertion and sweating, polyuria and polydipsia, "
            "and unintentional loss and four months’ duration.",
            serial=True,
        )
