"""Render local, model-specific results from validated probability distributions."""

from collections import Counter
from pathlib import Path

import pandas as pd

from dx_chat_entropy.compound.analysis import analyze
from dx_chat_entropy.compound.collect import Blocks
from dx_chat_entropy.compound.figures import render_figures
from dx_chat_entropy.feedback.storage import load_json_object


def _table(df: pd.DataFrame, labels: dict[str, str]) -> str:
    def cell(value):
        if pd.isna(value):
            return "NA"
        if isinstance(value, float):
            return f"{value:.3f}"
        return str(value)

    rows = [" | ".join(labels.values()), " | ".join(["---"] * len(labels))]
    for row in df[list(labels)].itertuples(index=False, name=None):
        rows.append(" | ".join(map(cell, row)))
    return "\n".join(f"| {r} |" for r in rows)


def write_report(folder: Path, rows: list[dict], blocks: Blocks, meta: dict) -> None:
    tables = analyze(rows, blocks)
    status, usage = Counter(), Counter()
    returned = set()
    for attempt in (folder / "attempts").glob("*.json"):
        record = load_json_object(attempt)
        status[record["status"]] += 1
        usage.update(record.get("usage", {}))
        if record.get("model"):
            returned.add(record["model"])
    model = ", ".join(sorted(returned)) or meta["model"]
    label = f"MODEL OUTPUT  /  {model}" if meta["live"] else "SYNTHETIC  /  SOFTWARE TEST ONLY"
    qc, probabilities = [], []
    for b, data in blocks.items():
        for row in rows:
            key = row["id"]
            p = data.get(key, {})
            qc.append(
                {
                    "block": b,
                    "id": key,
                    "case": row["case"],
                    "arm": row["arm"],
                    "valid": bool(p),
                    "zeros": sum(v == 0 for v in p.values()),
                    "blocked": bool(row["continue_from"] and row["continue_from"] not in data),
                }
            )
            probabilities.extend(
                {"block": b, "id": key, "diagnosis": k, "p": v} for k, v in p.items()
            )
    tables["quality"] = pd.DataFrame(qc)
    tables["probabilities"] = pd.DataFrame(probabilities, columns=["block", "id", "diagnosis", "p"])
    for name, frame in tables.items():
        frame.assign(source=label).to_csv(folder / f"{name}.csv", index=False)
    render_figures(tables, folder, label=label)
    n = len(blocks)
    complete = sum(len(b) for b in blocks.values())
    zeros = sum(bool(item["zeros"]) for item in qc)
    tokens = str(usage["total_tokens"]) if "total_tokens" in usage else "unavailable"
    primary = _table(
        tables["primary"],
        {
            "case": "Case",
            "size": "Size",
            "n": "Usable",
            "planned": "Planned",
            "median_r": "Median signed log₂ gap",
            "median_abs_r": "Median absolute log₂ gap",
            "q25_abs_r": "Q1",
            "q75_abs_r": "Q3",
            "median_fold": "Typical fold gap",
            "fraction_twofold": "Fraction ≥2×",
            "median_sd_r": "Median repeat SD",
        },
    )
    impact = _table(
        tables["impact"],
        {
            "case": "Case",
            "size": "Size",
            "n": "TV sets",
            "planned": "Planned",
            "median_tv": "Median TV",
            "median_abs_pp": "Target gap (pp)",
            "median_abs_dh_gap": "ΔH gap (bits)",
            "median_abs_kl_gap": "KL gap (bits)",
            "mean_switch": "Top changes",
            "n_switch": "Rankable sets",
        },
    )
    pairs = tables["edges_by_block"].query("features == '12' and added == '2'").copy()
    pairs.loc[pairs.r.isna(), ["marginal", "conditional"]] = float("nan")
    pairs = pairs.groupby("case", as_index=False).agg(
        n_blocks=("r", "count"),
        mean_marginal=("marginal", "mean"),
        mean_conditional=("conditional", "mean"),
        mean_r=("r", "mean"),
    )
    for key in ("marginal", "conditional", "r"):
        pairs[key] = 2.0 ** pairs["mean_" + key]
    example = _table(
        pairs,
        {
            "case": "Case",
            "n_blocks": "Paired blocks",
            "marginal": "Marginal LR",
            "conditional": "Conditional LR",
            "r": "Conditional / marginal",
            "mean_r": "Mean log₂ ratio",
        },
    )
    report = f"""# Combining diagnostic findings

**{label}**

Run `{meta["run_id"]}` used {n} blocks. {complete}/{len(qc)} distributions passed validation.
{zeros} contained a zero. {status.total()} attempts included {status["invalid"]} invalid responses,
{status["error"]} errors and {status["reserved"]} unresolved reservations.
Reported total tokens across recorded responses were {tokens}.

These estimates describe model behavior. They cannot establish clinical accuracy or learner skill.
C denotes Carter (ischemic cardiac vs musculoskeletal), T Torres (diabetes vs vascular),
and S Sperle (malignant uterine mass vs perimenopause). Size excludes Sperle’s fixed weight loss.

## What does the second finding add?

For Carter, compare sweating alone with sweating after exertional worsening.
For Torres, compare polydipsia alone with polydipsia after polyuria.
For Sperle, compare four months alone with four months after learning the loss was unintentional.
LRs and their ratio are geometric means over the same paired blocks.

{example}

## Conditional versus marginal evidence

A log₂ gap of ±1 means a twofold difference. Average signed changes across blocks before taking
magnitudes. Each pair contributes once. Whole sets with missing contrasts are excluded here.

{primary}

![Conditional and marginal evidence](fig1_conditional_lr.png)

## Changes to the full differential

TV is total variation, the fraction of mass that must move to match the two distributions.
Gaps are medians of absolute mean differences across sets. The last two columns describe
the mean fraction of top-diagnosis switches across rankable sets and its denominator.
See [impact.csv](impact.csv) for metric-specific counts and [sets.csv](sets.csv) for block counts.

{impact}

![Whole-distribution changes](fig2_posterior.png)

## Presentation and control comparisons

Compare serial and simultaneous delivery in matching orders. Only the first pair in each case
was tested in both orders. The [control table](controls.csv) also reports the separate effect
of adding the parent symptom in Sperle.

![Presentation and control checks](fig3_presentation.png)

The displayed contrasts share prompts and baselines. The spread reflects these selected
histories and the repeated calls. It is not a patient-level confidence interval.
"""
    (folder / "report.md").write_text(report, encoding="utf-8")
