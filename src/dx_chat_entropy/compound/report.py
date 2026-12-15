"""Render local, model-specific results from validated probability distributions."""

from collections import Counter
from pathlib import Path

import pandas as pd

from dx_chat_entropy.compound.analysis import analyze
from dx_chat_entropy.compound.collect import Blocks
from dx_chat_entropy.compound.comparison import comparison_tables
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


def _paired_gains(sets: pd.DataFrame) -> pd.DataFrame:
    """One paired difference per history, including for the pooled medians."""
    paired = sets[sets.method == "grouped"]
    rows = []
    for case, group in [*paired.groupby("case"), ("All", paired)]:
        for label, sample in (("All", group), ("Distinct", group[~group.same_inputs])):
            rows.append(
                {
                    "case": case,
                    "subset": label,
                    "planned": len(sample),
                    "n_lr": sample.gain_lr.count(),
                    "gain_lr": sample.gain_lr.median(),
                    "n_tv": sample.gain_tv.count(),
                    "gain_tv": sample.gain_tv.median(),
                }
            )
    return pd.DataFrame(rows)


def write_report(folder: Path, rows: list[dict], blocks: Blocks, meta: dict) -> None:
    tables = analyze(rows, blocks)
    tables.update(comparison_tables(rows, blocks))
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
    tokens = usage.get("total_tokens", "unavailable")
    prompt_tokens = usage.get("prompt_tokens", "unavailable")
    completion_tokens = usage.get("completion_tokens", "unavailable")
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
    repeatability = _table(
        tables["primary"],
        {
            "case": "Case",
            "size": "Size",
            "min_abs_r": "Min absolute gap",
            "max_abs_r": "Max absolute gap",
            "adjusted_ms": "Adjusted mean square",
            "mean_repeat_variance": "Repeat variance",
            "n_reversals": "Reversals",
            "n_directional": "Eligible directions",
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
    groups = tables["grouped_summary"]
    prediction = _table(
        groups,
        {
            "case": "Case",
            "method": "NB inputs",
            "planned": "Planned",
            "n_lr": "LR sets",
            "median_abs_lr": "Absolute log₂ LR gap",
            "median_sd_lr": "Repeat SD",
            "n_tv": "TV sets",
            "median_tv": "TV",
            "median_abs_dh_gap": "ΔH gap (bits)",
            "median_abs_kl_gap": "KL gap (bits)",
        },
    )
    gains = _table(
        _paired_gains(tables["grouped_sets"]),
        {
            "case": "Case",
            "subset": "Inputs",
            "planned": "Planned",
            "n_lr": "LR sets",
            "gain_lr": "Log₂ LR gain",
            "n_tv": "TV sets",
            "gain_tv": "TV gain",
        },
    )
    budget = tables["required_prompts"]
    counts = budget.groupby("case", as_index=False).agg(
        group_a=("group_a", "first"),
        group_b=("group_b", "first"),
        **{
            method: (method, "sum")
            for method in ("singleton", "grouped", "direct", "owen", "shapley")
        },
    )
    costs = _table(
        counts,
        {
            "case": "Case",
            "group_a": "A",
            "group_b": "B",
            "singleton": "Single NB",
            "grouped": "Grouped NB",
            "direct": "Direct joint",
            "owen": "Owen",
            "shapley": "Shapley",
        },
    )
    credits = _table(
        tables["attribution_summary"],
        {
            "case": "Case",
            "score": "Score",
            "n_blocks": "Paired blocks",
            "n": "Findings",
            "median_abs_gap": "Median absolute gap",
            "max_abs_gap": "Largest absolute gap",
            "median_sd_gap": "Repeat SD",
            "n_reversals": "Reversals",
            "n_directional": "Directional",
        },
    )
    cross = int(budget.cross_group.sum())
    identical = int(budget.same_inputs.sum())
    allocations = tables["attribution_by_block"]
    residuals = allocations[["shapley_residual", "owen_residual"]].abs().max().max()
    residual_text = f"{residuals:.2g}" if pd.notna(residuals) else "unavailable"
    effort = (
        meta["settings"].get("reasoning_effort", "unspecified")
        if meta["live"]
        else "inapplicable to synthetic data"
    )
    report = f"""# Combining diagnostic findings

**{label}**

Run `{meta["run_id"]}` requested `{meta["model"]}` with schedule seed {meta["seed"]}.
Reasoning effort was {effort}.
The run used {n} blocks. {complete}/{len(qc)} distributions passed validation.
Of the validated distributions, {zeros} contained a zero probability.

| Attempts | Invalid responses | Provider errors | Unresolved reservations |
| --- | --- | --- | --- |
| {status.total()} | {status["invalid"]} | {status["error"]} | {status["reserved"]} |

| Prompt tokens | Completion tokens | Total tokens |
| --- | --- | --- |
| {prompt_tokens} | {completion_tokens} | {tokens} |

Counts cover recorded replies. A missing reply or usage record may leave some tokens uncounted.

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

### How large are the gaps relative to repeat variability?

For each complete contrast, subtract its sample variance divided by the block count from
its squared mean log₂ gap. Compare the average of these adjusted values with the average
single-block variance for the same contrasts. Both use squared log₂ units. Negative estimates
can occur with few repeats. The correction assumes independent blocks with stable means.

{repeatability}

Ranges refer to absolute mean log₂ gaps. Reversals compare mean marginal and conditional
effects in both directions of each pair. Eligible directions have complete repeats and
nonzero effects. [Primary estimates](primary.csv) also give signed quartiles and ranges.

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

## Does grouping improve the predicted differential?

The comparison covers {cross} histories spanning both groups. Single-finding and grouped
naïve Bayes (NB) use the same baseline. Each method is compared with the direct joint
assessment on the same valid repeats for each outcome. Entries are medians across sets.
Signed gaps are averaged before taking magnitudes. TV is averaged within sets.
See [grouped_summary.csv](grouped_summary.csv) for all denominators and top-rank changes.

{prediction}

For {identical} pairs, both methods receive identical inputs. The remaining {cross - identical}
histories can distinguish the methods. For each history, subtract grouped error from
single-finding error for absolute log₂ LR and TV. Positive gains favor grouping.
The table shows median paired gains for all histories and for those with distinct inputs.
The pooled rows give each usable history equal weight.

{gains}

## What would each method cost on its own?

A and B list feature IDs. Each budget counts unique prompts per repeat, including baseline.
Predicting the cross-group histories directly needs those histories plus one baseline per
case. Attributing credit to each finding under unrestricted orders requires the entire grid.
The methods share prompts here. Do not add these budgets. No extra model calls are made.
See [required_prompts.csv](required_prompts.csv) and [cost_error.csv](cost_error.csv).

{costs}

![Model calls and approximation error](fig4_cost_error.png)

## Does grouping change who gets credit?

For each complete case, Shapley averages all orders and Owen keeps each group contiguous.
Each uses the same fixed presentation of each subset. The numbers below measure differences
in credit under these two rules. Each rule allocates the same total score. The largest
absolute residual among available allocations was {residual_text}.

Scores measure change in log₂ odds (log2_lr), entropy reduction in bits (dh) and KL
divergence from baseline in bits (kl). Gaps are Owen minus Shapley, averaged within
finding across paired repeats before taking magnitudes. Directional counts exclude zero
credits. [attribution.csv](attribution.csv) includes the paired means and repeat counts.

{credits}

![Credit by feature](fig5_attribution.png)

The displayed contrasts share prompts and baselines. The spread reflects these selected
histories and the repeated calls. It is not a patient-level confidence interval.
"""
    (folder / "report.md").write_text(report, encoding="utf-8")
