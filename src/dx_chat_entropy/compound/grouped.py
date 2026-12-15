"""Compare two forms of naïve Bayes on the same histories spanning both groups."""

from __future__ import annotations

import re
from math import nan

import pandas as pd

from dx_chat_entropy.compound.analysis import Block, _compare, _information, _log_odds, _naive

_KEYS = ["case", "size", "features", "part_a", "part_b", "same_inputs"]
_METRICS = ["lr", "tv", "pp", "dh_gap", "kl_gap", "switch"]


def _crossings(manifest: list[dict], groups: dict[str, tuple[str, str]]):
    for row in manifest:
        if row["arm"] != "grid":
            continue
        case = row["case"]
        features = "".join(row["feature_order"])
        # Preserve grid order even when group membership is nonconsecutive.
        a, b = ("".join(f for f in features if f in g) for g in groups[case])
        if a and b:
            yield (
                row,
                {
                    "case": case,
                    "size": len(features),
                    "features": features,
                    "part_a": a,
                    "part_b": b,
                    "same_inputs": len(features) == 2,
                },
            )


def _evaluate(data: Block, row: dict, keys: dict):
    prefix = f"grid-{keys['case']}-"
    pair = row["contrast"]
    base, joint = data.get(prefix + "0"), data.get(row["id"])
    z0 = _log_odds(base, pair)
    observed = _log_odds(joint, pair) - z0
    direct_info = _information(base, joint, "joint")
    components = {"singleton": keys["features"], "grouped": [keys["part_a"], keys["part_b"]]}
    for method, parts in components.items():
        inputs = [data.get(prefix + part) for part in parts]
        predicted = _naive(base, inputs)
        # A zero outside the nominated pair can block the posterior but leave this LR defined.
        estimate = sum(_log_odds(p, pair) - z0 for p in inputs)
        metrics = {
            **keys,
            "method": method,
            "joint_log2_lr": observed,
            "predicted_log2_lr": estimate,
            "lr": observed - estimate,
            **_compare(joint, predicted, pair[0]),
            **direct_info,
            **_information(base, predicted, "predicted"),
        }
        for key in ("dh", "kl"):
            metrics[key + "_gap"] = metrics[key + "_joint"] - metrics[key + "_predicted"]
        yield metrics, joint, predicted


def _paired_sets(frame: pd.DataFrame) -> pd.DataFrame:
    """Use the same valid blocks per metric before computing the signed mean or SD."""
    paired = frame.copy()
    valid = paired.groupby(["block", "case", "features"])[_METRICS].transform("count") == 2
    paired[_METRICS] = paired[_METRICS].where(valid)
    stats = {
        f"{agg}_{metric}": (metric, fn)
        for metric in _METRICS
        for agg, fn in (("mean", "mean"), ("n", "count"), ("sd", "std"))
    }
    sets = paired.groupby([*_KEYS, "method"], as_index=False).agg(**stats)
    # Positive gain means grouping brought this set closer to the direct assessment.
    for metric in ("lr", "tv"):
        errors = sets.pivot(index=["case", "features"], columns="method", values=f"mean_{metric}")
        gain = errors.singleton.abs() - errors.grouped.abs()
        sets = sets.join(gain.rename(f"gain_{metric}"), on=["case", "features"])
    return sets


def _summary(sets: pd.DataFrame) -> pd.DataFrame:
    work = sets.copy()
    stats = {"planned": ("features", "size"), "median_sd_lr": ("sd_lr", "median")}
    for metric in _METRICS:
        field = "mean_" + metric
        stats["n_" + metric] = (field, "count")
        if metric == "switch":
            stats["mean_switch"] = (field, "mean")
        elif metric == "tv":
            stats["median_tv"] = (field, "median")
        else:
            work["abs_" + metric] = work[field].abs()
            stats["median_abs_" + metric] = ("abs_" + metric, "median")
    # Every crossing pair has identical inputs by construction. Also report larger sets.
    work["distinct"] = ~work.same_inputs
    stats["planned_distinct"] = ("distinct", "sum")
    for metric in ("lr", "tv"):
        gain = "gain_" + metric
        work["distinct_" + gain] = work[gain].where(work.distinct)
        stats["median_" + gain] = (gain, "median")
        stats["n_distinct_" + metric] = ("distinct_" + gain, "count")
        stats["median_distinct_" + gain] = ("distinct_" + gain, "median")
    return work.groupby(["case", "method"], as_index=False).agg(**stats)


def grouped_tables(
    manifest: list[dict], blocks: dict[int, Block], groups: dict[str, tuple[str, str]]
) -> dict[str, pd.DataFrame]:
    """Keep raw predictions for audit and compare methods using paired blocks per outcome.

    The singleton method uses individual findings. The grouped method uses the observed
    intersection of the history with each prespecified group. Each uses the same baseline.
    """
    if not blocks:
        raise ValueError("At least one planned block is required")
    estimates, posteriors = [], []
    for row, keys in _crossings(manifest, groups):
        diagnoses = re.findall(r"^(D\d+) ", row["user"], re.MULTILINE)
        for block, data in sorted(blocks.items()):
            for metrics, joint, predicted in _evaluate(data, row, keys):
                estimates.append({"block": block, **metrics})
                for diagnosis in diagnoses:
                    direct = (joint or {}).get(diagnosis, nan)
                    estimate = (predicted or {}).get(diagnosis, nan)
                    posteriors.append(
                        {
                            "block": block,
                            **keys,
                            "method": metrics["method"],
                            "diagnosis": diagnosis,
                            "p_joint": direct,
                            "p_predicted": estimate,
                            "gap_pp": 100 * (direct - estimate),
                        }
                    )
    frame = pd.DataFrame(estimates)
    sets = _paired_sets(frame)
    return {
        "grouped_posteriors": pd.DataFrame(posteriors),
        "grouped_by_block": frame,
        "grouped_sets": sets,
        "grouped_summary": _summary(sets),
    }
