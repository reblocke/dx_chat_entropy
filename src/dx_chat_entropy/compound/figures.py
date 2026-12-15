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
        if "cost_error" in tables:
            _cost_figure(tables["cost_error"], out, label)
            _credit_figure(tables["attribution"], out, label)


def _comparison_canvas(label, title, height):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(figsize=(9.35, height), facecolor="white")
    FigureCanvasAgg(fig)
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
    fig.text(0.025, 1 - 0.5 / height, title, size=14, weight="bold", color=_INK, va="center")
    return fig


def _save_comparison(fig, out, name, caption):
    fig.text(
        0.025,
        0.14 / fig.get_figheight(),
        caption,
        size=8.1,
        linespacing=1.42,
        va="bottom",
        color=_INK,
    )
    for extension in ("pdf", "png"):
        fig.savefig(out / f"{name}.{extension}", dpi=320, bbox_inches="tight", pad_inches=0.12)
    fig.clear()


def _cost_figure(data, out, label):
    """Use a common scale across cases for each prediction discrepancy."""
    from matplotlib.ticker import MaxNLocator

    columns = [
        ("log2_lr", "Log₂ LR gap"),
        ("tv", "Total variation"),
        ("dh", "ΔH gap (bits)"),
        ("kl", "KL gap (bits)"),
    ]
    fig = _comparison_canvas(
        label, "How does prediction error vary with the number of prompts?", 6.65
    )
    axes = fig.subplots(3, 4)
    fig.subplots_adjust(top=0.775, bottom=0.24, left=0.14, right=0.98, wspace=0.39, hspace=0.45)
    fig.text(
        0.025,
        0.852,
        "Each panel compares single-finding naïve Bayes (triangle), "
        "grouped naïve Bayes (diamond) and direct assessment (open circle).",
        size=9,
        color=_INK,
    )
    for j, (metric, title) in enumerate(columns):
        panel = data[(data.task == "prediction") & (data.metric == metric)]
        limit = panel.median_gap.max()
        limit = limit if pd.notna(limit) and limit > 1e-10 else 0.01
        axes[0, j].set_title(title, size=10, color=_INK, weight="bold", pad=10)
        for i, (case, (name, color)) in enumerate(_CASES.items()):
            ax = axes[i, j]
            sub = panel[panel.case == case].sort_values("calls")
            x = sub.calls.to_numpy()
            y = sub.median_gap.to_numpy()
            if j == 0:
                ax.text(
                    -0.77,
                    0.48,
                    name,
                    transform=ax.transAxes,
                    va="center",
                    weight="bold",
                    color=color,
                    size=9,
                )
            ax.set_ylim(-limit * 0.10, limit * 1.55)
            pad = (x[-1] - x[0]) * 0.20
            ax.set_xlim(x[0] - pad, x[-1] + pad)
            ax.set_xticks(x)
            ax.spines[:].set_visible(False)
            ax.tick_params(axis="both", length=0, labelsize=7.6, colors=_INK, pad=3)
            ax.yaxis.set_major_locator(MaxNLocator(nbins=3, min_n_ticks=2, prune="upper"))
            ax.grid(axis="y", color="#E1EAEE", lw=0.65)
            ax.axhline(0, color="#96ABB8", lw=0.8)
            if not sub.n.any():
                ax.text(
                    0.5,
                    0.5,
                    "No paired data",
                    transform=ax.transAxes,
                    ha="center",
                    fontsize=8,
                    color=_INK,
                )
                continue
            for k, marker in enumerate(("^", "D")):
                ax.scatter(
                    x[k],
                    y[k],
                    marker=marker,
                    s=36,
                    color=color,
                    edgecolor="white",
                    lw=0.7,
                    zorder=3,
                )
            ax.scatter(x[-1], y[-1], s=32, facecolor="white", edgecolor=color, lw=1.35, zorder=3)
            for k, (calls, gap) in enumerate(zip(x[:-1], y[:-1], strict=True)):
                value = "<0.001" if 0 < gap < 0.001 else f"{gap:.3f}"
                ax.annotate(
                    value,
                    (calls, gap),
                    xytext=(10 * k, 6),
                    textcoords="offset points",
                    color=color,
                    fontsize=7.5,
                    weight="bold",
                    ha="center",
                )
            ax.text(
                1,
                0.95,
                f"{sub.n.iloc[0]}/{sub.planned.iloc[0]}",
                transform=ax.transAxes,
                ha="right",
                va="top",
                fontsize=7.4,
                color=_INK,
            )
    fig.text(
        0.55,
        0.171,
        "Distinct prompts needed per case and repeat",
        ha="center",
        size=9,
        color=_INK,
        weight="bold",
    )
    _save_comparison(
        fig,
        out,
        "fig4_cost_error",
        "Each point shows the median across matched histories. Counts give usable / "
        "planned histories. Direct assessment has zero error by definition.\n"
        "For log₂ likelihood ratios (LR), entropy reduction (ΔH) and KL divergence from "
        "baseline, take the absolute mean gap across paired repeats.\n"
        "Total variation averages the probability mass shifted per repeat. Prompt budgets "
        "include baselines and exclude controls and retries.\n"
        "All comparisons measure agreement with the model’s direct assessment. Clinical "
        "accuracy remains unknown.",
    )


_FEATURE_NAMES = {
    "C": [
        "Exertional worsening",
        "Sweating",
        "Shortness of breath",
        "Nonpleuritic pain",
        "Not reproduced by touch",
    ],
    "T": ["Polyuria", "Polydipsia", "Nocturia", "Tingling in toes", "Reduced vibration"],
    "S": ["Unintentional loss", "Four months", "Five pounds", "Unchanged diet"],
}


def _credit_figure(data, out, label):
    from matplotlib.ticker import MaxNLocator

    fig = _comparison_canvas(
        label, "How does keeping findings together change individual credit?", 6.3
    )
    axes = fig.subplots(1, 3)
    fig.subplots_adjust(top=0.78, bottom=0.185, left=0.342, right=0.974, wspace=0.31)
    fig.text(
        0.025,
        0.845,
        "Open circle    Shapley     •     Filled diamond    Owen",
        color=_INK,
        weight="bold",
        size=8.6,
    )
    for x, title in ((0.025, "Case"), (0.111, "Group"), (0.174, "Finding")):
        fig.text(x, 0.795, title, weight="bold", color=_INK, size=8.4)
    for col, (score, title) in enumerate(
        [("log2_lr", "Log₂ LR"), ("dh", "ΔH (bits)"), ("kl", "KL (bits)")]
    ):
        ax = axes[col]
        rows = data[data.score == score].copy()
        rows["case_order"] = rows.case.map({k: i for i, k in enumerate(_CASES)})
        rows = rows.sort_values(["case_order", "group", "feature"])
        bound = rows[["mean_shapley", "mean_owen"]].abs().max().max()
        bound = bound * 1.1 if pd.notna(bound) and bound > 1e-10 else 0.01
        ax.set_xlim(-bound, bound)
        ax.set_ylim(len(rows) - 0.5, -0.5)
        ax.set_yticks([])
        ax.spines[:].set_visible(False)
        ax.tick_params(labelsize=8, colors=_INK, length=0, pad=5)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
        ax.axvline(0, color="#96ABB8", lw=0.9)
        ax.grid(axis="x", color="#E1EAEE", lw=0.65)
        ax.set_title(title, loc="left", size=9, pad=7, color=_INK, weight="bold")
        prev = None
        for i, row in enumerate(rows.itertuples()):
            name, color = _CASES[row.case]
            y = 0.78 - (i + 0.5) * 0.595 / len(rows)
            if prev != row.case:
                if i:
                    ax.axhline(i - 0.5, color="#ACC0CA", lw=0.8)
                if col == 0:
                    fig.text(0.025, y, name, color=color, weight="bold", size=8, va="center")
                ax.text(
                    1.03,
                    i,
                    f"{row.n_blocks}/{row.planned_blocks}",
                    transform=ax.get_yaxis_transform(),
                    color=color,
                    va="center",
                    size=7.4,
                )
            if col == 0:
                fig.text(
                    0.13, y, row.group, va="center", size=8, color=color, weight="bold", ha="center"
                )
                fig.text(
                    0.174,
                    y,
                    _FEATURE_NAMES[row.case][int(row.feature) - 1],
                    va="center",
                    size=7.7,
                    color=_INK,
                )
            if row.n_blocks:
                a, b = row.mean_shapley, row.mean_owen
                ax.plot([a, b], [i, i], lw=1.2, color=color)
                ax.scatter(a, i, facecolors="white", edgecolors=color, lw=1.1, s=38, zorder=3)
                ax.scatter(
                    b, i, marker="D", color=color, edgecolor="white", lw=0.45, s=15, zorder=4
                )
            else:
                ax.text(
                    0.5,
                    i,
                    "NA",
                    transform=ax.get_yaxis_transform(),
                    va="center",
                    ha="center",
                    size=7,
                    color=_INK,
                )
            prev = row.case
    _save_comparison(
        fig,
        out,
        "fig5_attribution",
        "Each point averages credit over paired repeats. "
        "Counts beside each case show paired / planned repeats for that score.\n"
        "Shapley averages all orders. Owen keeps each group "
        "together. Both allocate the same total change within a repeat.\n"
        "ΔH measures entropy reduction and KL measures "
        "divergence from baseline. Sperle’s baseline includes weight loss.\n"
        "Across cases, Owen requires 52 distinct subset prompts per repeat and Shapley "
        "requires 80.",
    )
