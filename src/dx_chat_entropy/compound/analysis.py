"""Paired contrasts of model probabilities. All evidence weights use base two."""

from __future__ import annotations

import re
from math import log2, nan

import numpy as np
import pandas as pd

Vector = dict[str, float]
Block = dict[str, Vector]


def _log_odds(p: Vector | None, pair: list[str]) -> float:
    if p is None or not all(p[k] > 0 for k in pair):
        return nan
    return log2(p[pair[0]]) - log2(p[pair[1]])


def _naive(base: Vector | None, singles: list[Vector | None]) -> Vector | None:
    """An absent baseline class makes its LR undefined. Retain singleton zeros."""
    if not base or not all(base.values()) or None in singles:
        return None
    with np.errstate(divide="ignore"):
        log_p = np.log([[p[k] for k in base] for p in singles])
    scores = log_p.sum(axis=0) - (len(singles) - 1) * np.log(list(base.values()))
    if not np.isfinite(scores).any():
        return None
    weights = np.exp(scores - max(scores))
    return dict(zip(base, weights / weights.sum(), strict=True))


def _entropy(p: Vector) -> float:
    return -sum(v * log2(v) for v in p.values() if v)


def _information(base: Vector | None, p: Vector | None, label: str) -> dict:
    dh = kl = nan
    if base and p:
        dh = _entropy(base) - _entropy(p)
        if all(base[k] > 0 for k in p if p[k]):
            kl = sum(v * (log2(v) - log2(base[k])) for k, v in p.items() if v)
    return {f"dh_{label}": dh, f"kl_{label}": kl}


def _top(p: Vector) -> str | None:
    best = max(p.values())
    winners = [k for k, v in p.items() if best - v <= 1e-12]
    return winners[0] if len(winners) == 1 else None


def _compare(a: Vector | None, b: Vector | None, target: str) -> dict:
    tv = pp = switch = nan
    if a and b:
        tv = sum(abs(v - b[k]) for k, v in a.items()) / 2
        pp = (a[target] - b[target]) * 100
        i, j = _top(a), _top(b)
        if i and j:
            switch = float(i != j)
    return {"tv": tv, "pp": pp, "switch": switch}


def _controls(data: Block, case: str, pair: list[str]):
    """Compute endpoint and increment differences from separate conversations."""
    grid = f"grid-{case}-"
    serial = f"serial-{case}-"
    forward, reverse = grid + "12", f"reverse-{case}-21"
    checks = [
        ("serial_vs_joint_12", serial + "12", forward),
        ("serial_vs_joint_21", serial + "21", reverse),
        ("serial_order", serial + "12", serial + "21"),
        ("joint_order", forward, reverse),
    ]
    if case == "C":
        checks += [
            ("duplicate_Y_after_X", "duplicate-C-XY", "duplicate-C-X"),
            ("duplicate_X_after_Y", "duplicate-C-XY", "duplicate-C-Y"),
            ("location_after_pressure", "entailment-C-PL", "entailment-C-P"),
            ("pressure_after_location", "entailment-C-PL", "entailment-C-L"),
        ]
    if case == "S":
        checks.append(("weight_loss", grid + "0", "parent-S-bare"))
    for name, left, right in checks:
        a, b = data.get(left), data.get(right)
        first, second = _log_odds(a, pair), _log_odds(b, pair)
        observed = implied = nan
        if name.startswith("serial_vs_joint"):
            initial = left[-2]
            observed = first - _log_odds(data.get(serial + initial), pair)
            implied = second - _log_odds(data.get(grid + initial), pair)
        yield {
            "case": case,
            "comparison": name,
            "left_id": left,
            "right_id": right,
            "delta": first - second,
            "serial_increment": observed,
            "joint_increment": implied,
            "increment_gap": observed - implied,
            **_compare(a, b, pair[0]),
        }


def _grid(data: Block, case: str, pair: list[str], features: str, ids: list[str]):
    """Separate four-state interaction contrasts from full-set posterior differences."""
    prefix = f"grid-{case}-"
    base = data.get(prefix + "0")
    joint = data.get(prefix + features)
    singles = [data.get(prefix + f) for f in features]
    nb = _naive(base, singles)
    z0, zf = _log_odds(base, pair), _log_odds(joint, pair)
    edges = []
    for f, alone in zip(features, singles, strict=True):
        prev = features.replace(f, "")
        marginal = _log_odds(alone, pair) - z0
        conditional = zf - _log_odds(data.get(prefix + prev), pair)
        edges.append(
            {
                "added": f,
                "previous": prev,
                "marginal": marginal,
                "conditional": conditional,
                "r": conditional - marginal,
                # Pair directions have identical r but different component LRs.
                "include": len(features) != 2 or f == features[-1],
            }
        )
    naive_lr = sum(e["marginal"] for e in edges)
    effect = {
        "D": zf - z0 - naive_lr,
        "joint_log2_lr": zf - z0,
        "nb_log2_lr": naive_lr,
        **_compare(joint, nb, pair[0]),
        **_information(base, joint, "joint"),
        **_information(base, nb, "nb"),
    }
    for metric in ("dh", "kl"):
        effect[metric + "_gap"] = effect[metric + "_joint"] - effect[metric + "_nb"]
    probabilities = []
    for key in ids:
        observed = (joint or {}).get(key, nan)
        predicted = (nb or {}).get(key, nan)
        probabilities.append(
            {
                "diagnosis": key,
                "p_base": (base or {}).get(key, nan),
                "p_joint": observed,
                "p_nb": predicted,
                "gap_pp": 100 * (observed - predicted),
            }
        )
    return edges, effect, probabilities


def _repeat_means(df, keys, metrics, main):
    stats = {f"mean_{m}": (m, "mean") for m in metrics}
    stats.update({f"n_{m}": (m, "count") for m in metrics})
    stats[f"sd_{main}"] = (main, "std")
    return df.groupby(keys, as_index=False).agg(**stats).rename(columns={f"n_{main}": "n_blocks"})


def _primary(edges: pd.DataFrame, repeats: int) -> pd.DataFrame:
    """Equal sets within size, equal final additions within sets, symmetric pairs once."""
    rows = []
    for (case, size), directions in edges.groupby(["case", "size"]):
        group = directions[directions.include]
        # Both directions of a pair can reverse even though they share a single gap.
        reversals = directions.reversal.dropna()
        valid = group[group.complete]
        x = valid.abs_mean_r
        median = x.median()
        adjusted = valid.mean_r**2 - valid.sd_r**2 / repeats
        rows.append(
            {
                "case": case,
                "size": size,
                "planned": len(group),
                "n": len(x),
                "median_r": valid.mean_r.median(),
                "median_abs_r": median,
                "q25_abs_r": x.quantile(0.25),
                "q75_abs_r": x.quantile(0.75),
                "min_abs_r": x.min(),
                "max_abs_r": x.max(),
                "median_fold": 2.0**median if median < 1024 else nan,
                "fraction_twofold": (x >= 1).mean(),
                "median_sd_r": valid.sd_r.median() if repeats > 1 else nan,
                "adjusted_ms": adjusted.mean(),
                "mean_repeat_variance": (valid.sd_r**2).mean(),
                "n_directional": len(reversals),
                "n_reversals": int(reversals.sum()),
                "q25_r": valid.mean_r.quantile(0.25),
                "q75_r": valid.mean_r.quantile(0.75),
                "min_r": valid.mean_r.min(),
                "max_r": valid.mean_r.max(),
            }
        )
    return pd.DataFrame(rows)


def _impact(sets: pd.DataFrame) -> pd.DataFrame:
    """Summarize each endpoint over sets, retaining metric-specific denominators."""
    df = sets.copy()
    stats = {"planned": ("features", "size"), "n": ("mean_tv", "count")}
    for col in ("D", "pp", "dh_gap", "kl_gap"):
        df["abs_" + col] = df["mean_" + col].abs()
        stats["median_" + col] = ("mean_" + col, "median")
        stats["median_abs_" + col] = ("abs_" + col, "median")
        stats["n_" + col] = ("abs_" + col, "count")
    return df.groupby(["case", "size"], as_index=False).agg(
        **stats,
        median_tv=("mean_tv", "median"),
        mean_switch=("mean_switch", "mean"),
        n_switch=("mean_switch", "count"),
    )


def analyze(manifest: list[dict], blocks: dict[int, Block]) -> dict[str, pd.DataFrame]:
    """Inputs are normalized vectors by block and prompt ID. Omit invalid responses.

    The manifest defines the full denominator, including prompts missing in every block.
    The primary table uses complete sets. Other estimates carry available-block counts.
    """
    if not blocks:
        raise ValueError("At least one planned block is required")
    grids = [row for row in manifest if row["arm"] == "grid"]
    contrasts = {row["case"]: row["contrast"] for row in grids}
    ids = {r["case"]: re.findall(r"^(D\d+) ", r["user"], re.MULTILINE) for r in grids}
    edges, sets, controls, posteriors = [], [], [], []
    for block, data in sorted(blocks.items()):
        for case, pair in contrasts.items():
            controls.extend({"block": block, **row} for row in _controls(data, case, pair))
        for row in grids:
            features = "".join(row["feature_order"])
            if len(features) < 2:
                continue
            case = row["case"]
            keys = {"block": block, "case": case, "size": len(features), "features": features}
            additions, impact, probabilities = _grid(
                data, case, contrasts[case], features, ids[case]
            )
            posteriors.extend({**keys, **p} for p in probabilities)
            edges.extend({**keys, **e} for e in additions)
            sets.append({**keys, **impact})

    e, s, c = map(pd.DataFrame, (edges, sets, controls))
    keys = ["case", "size", "features"]
    summary = _repeat_means(
        e, keys + ["added", "previous", "include"], ["marginal", "conditional", "r"], "r"
    )
    summary["abs_mean_r"] = summary.mean_r.abs()
    summary["complete"] = summary.groupby(keys).n_blocks.transform("min") == len(blocks)
    # Reversal is directional even for pairs, so retain both directions.
    m, cnd = summary.mean_marginal, summary.mean_conditional
    directional = (m.abs() > 1e-12) & (cnd.abs() > 1e-12) & (summary.n_blocks == len(blocks))
    summary["reversal"] = (m * cnd < 0).astype(float).where(directional)
    grouped = _repeat_means(s, keys, s.columns.drop(["block", *keys]), "tv")
    checks = ["case", "comparison", "left_id", "right_id"]
    return {
        "edges_by_block": e,
        "edges": summary,
        "primary": _primary(summary, len(blocks)),
        "posteriors": pd.DataFrame(posteriors),
        "sets_by_block": s,
        "sets": grouped,
        "impact": _impact(grouped),
        "controls_by_block": c,
        "controls": _repeat_means(c, checks, c.columns.drop(["block", *checks]), "delta"),
    }
