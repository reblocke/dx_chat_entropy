"""Exact Shapley and Owen credits for the fixed-presentation subset experiment."""

from __future__ import annotations

from itertools import combinations
from math import comb, fsum, isclose, isfinite, nan

import pandas as pd

from .analysis import Block, _information, _log_odds


def _preceding(others):
    """Probability that exactly this subset precedes one specified item in a random order."""
    n = len(others) + 1
    for k in range(n):
        weight = 1 / (n * comb(n - 1, k))
        for subset in combinations(others, k):
            yield frozenset("".join(subset)), weight


def _allocate(values: dict[frozenset[str], float], groups: tuple[str, ...]):
    """Average over orders of groups and independently over orders inside each group.

    A single group yields unrestricted Shapley values. Require all weighted terms for
    each credit, never renormalizing weights when an input is unavailable.
    """
    credits = {}
    for group in groups:
        others = tuple(g for g in groups if g != group)
        for f in group:
            terms = []
            for earlier, outer_weight in _preceding(others):
                for peers, inner_weight in _preceding(group.replace(f, "")):
                    before = earlier | peers
                    delta = values.get(before | {f}, nan) - values.get(before, nan)
                    terms.append(outer_weight * inner_weight * delta)
            credits[f] = fsum(terms)

    # Both methods must exhaust the change in this score, even with interactions.
    total = values.get(frozenset(credits), nan) - values.get(frozenset(), nan)
    allocated = fsum(credits.values())
    if isfinite(allocated) and not isclose(allocated, total, abs_tol=1e-10, rel_tol=1e-10):
        raise ArithmeticError("Attribution credits do not sum to the total score change")
    return credits, allocated - total


def _case_scores(grid, data: Block):
    """Each score uses the same baseline throughout, including fixed facts."""
    baseline = next(row for row in grid if not row["feature_order"])
    base = data.get(baseline["id"])
    pair = baseline["contrast"]
    z0 = _log_odds(base, pair)
    scores = {"log2_lr": {}, "dh": {}, "kl": {}}
    for row in grid:
        features = frozenset(row["feature_order"])
        p = data.get(row["id"])
        info = _information(base, p, "subset")
        scores["log2_lr"][features] = _log_odds(p, pair) - z0
        scores["dh"][features] = info["dh_subset"]
        scores["kl"][features] = info["kl_subset"]
    return scores


def _paired_estimates(rows: pd.DataFrame) -> pd.DataFrame:
    paired = rows.gap.notna()
    estimates = (
        rows.assign(
            matched_shapley=rows.shapley.where(paired), matched_owen=rows.owen.where(paired)
        )
        .groupby(["case", "score", "group", "feature"], as_index=False)
        .agg(
            planned_blocks=("block", "size"),
            n_shapley=("shapley", "count"),
            n_owen=("owen", "count"),
            n_blocks=("gap", "count"),
            mean_shapley=("matched_shapley", "mean"),
            mean_owen=("matched_owen", "mean"),
            mean_gap=("gap", "mean"),
            sd_gap=("gap", "std"),
        )
    )
    estimates["abs_mean_gap"] = estimates.mean_gap.abs()
    a, b = estimates.mean_owen, estimates.mean_shapley
    directional = (a.abs() > 1e-12) & (b.abs() > 1e-12)
    estimates["reversal"] = (a * b < 0).astype(float).where(directional)
    return estimates


def attribution_tables(
    manifest: list[dict], blocks: dict[int, Block], groups: dict[str, tuple[str, ...]]
) -> dict[str, pd.DataFrame]:
    """Compare unrestricted and group-contiguous feature credits on each case's full grid."""
    records = []
    for case, partition in groups.items():
        grid = [r for r in manifest if r["arm"] == "grid" and r["case"] == case]
        all_features = "".join(partition)
        for block, data in sorted(blocks.items()):
            for score, values in _case_scores(grid, data).items():
                shapley, shapley_residual = _allocate(values, (all_features,))
                owen, owen_residual = _allocate(values, partition)
                for index, group in enumerate(partition):
                    for f in group:
                        records.append(
                            {
                                "block": block,
                                "case": case,
                                "score": score,
                                "group": chr(ord("A") + index),
                                "feature": f,
                                "total": values.get(frozenset(all_features), nan),
                                "shapley": shapley[f],
                                "owen": owen[f],
                                "gap": owen[f] - shapley[f],
                                "shapley_residual": shapley_residual,
                                "owen_residual": owen_residual,
                            }
                        )

    rows = pd.DataFrame(records)
    estimates = _paired_estimates(rows)
    # Each Shapley credit requires the entire grid. Paired blocks therefore coincide
    # across features within a case and score, even when extra Owen credits exist.
    summary = estimates.groupby(["case", "score"], as_index=False).agg(
        planned=("feature", "size"),
        n=("mean_gap", "count"),
        planned_blocks=("planned_blocks", "first"),
        n_blocks=("n_blocks", "first"),
        median_abs_gap=("abs_mean_gap", "median"),
        max_abs_gap=("abs_mean_gap", "max"),
        median_sd_gap=("sd_gap", "median"),
        n_directional=("reversal", "count"),
        n_reversals=("reversal", "sum"),
    )
    summary["n_reversals"] = summary.n_reversals.astype(int)
    return {
        "attribution_by_block": rows,
        "attribution": estimates,
        "attribution_summary": summary,
    }
