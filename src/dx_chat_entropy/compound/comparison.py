"""Compare grouped estimates and credit rules without changing the elicited histories."""

from pathlib import Path

import pandas as pd
import yaml

from dx_chat_entropy.compound.attribution import attribution_tables
from dx_chat_entropy.compound.collect import Blocks
from dx_chat_entropy.compound.grouped import grouped_tables
from dx_chat_entropy.paths import find_repo_root

Groups = dict[str, tuple[str, str]]


def load_groups(root: Path | None = None) -> Groups:
    """Require a disjoint, exhaustive partition of each case's varying findings."""
    path = (root or find_repo_root()) / "config" / "compound_features.yaml"
    cases = yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]
    groups = {}
    for case, spec in cases.items():
        parts = spec.get("groups")
        expected = sorted(f for f in spec["features"] if f.isdigit())
        if (
            not isinstance(parts, list)
            or len(parts) != 2
            or not all(isinstance(g, str) and g for g in parts)
            or sorted("".join(parts)) != expected
        ):
            raise ValueError(f"Expected two nonempty, disjoint groups covering case {case}")
        groups[case] = tuple(parts)
    return groups


def _requirements(rows: list[dict], groups: Groups) -> pd.DataFrame:
    """Unique grid states required to answer each question, with shared baselines."""
    records = []
    for row in rows:
        if row["arm"] != "grid":
            continue
        case = row["case"]
        a, b = groups[case]
        s = set(row["feature_order"])
        crosses = bool(s.intersection(a) and s.intersection(b))
        # In a group-contiguous prefix, at most one group can be partially present.
        partial = sum(0 < len(s.intersection(g)) < len(g) for g in (a, b))
        records.append(
            {
                "case": case,
                "id": row["id"],
                "group_a": a,
                "group_b": b,
                "cross_group": crosses,
                "same_inputs": crosses and len(s) == 2,
                "singleton": len(s) <= 1,
                "grouped": not crosses,
                "direct": not s or crosses,
                "owen": partial <= 1,
                "shapley": True,
            }
        )
    return pd.DataFrame(records)


def _cost_errors(grid, grouped, attribution, repeats):
    """Planned standalone call budgets. Zero means a method compared with itself."""
    records = []
    counts = grid.groupby("case")[["singleton", "grouped", "direct", "owen", "shapley"]].sum()

    def add(case, task, metric, method, n, planned, gap, reference):
        calls = int(counts.loc[case, method])
        records.append(
            {
                "case": case,
                "task": task,
                "metric": metric,
                "method": method,
                "reference": reference,
                "is_reference": method == reference,
                "calls": calls,
                "calls_all_blocks": calls * repeats,
                "n": n,
                "planned": planned,
                "median_gap": gap if n else float("nan"),
            }
        )

    for row in grouped.itertuples():
        for metric, n, gap in (
            ("log2_lr", row.n_lr, row.median_abs_lr),
            ("tv", row.n_tv, row.median_tv),
            ("dh", row.n_dh_gap, row.median_abs_dh_gap),
            ("kl", row.n_kl_gap, row.median_abs_kl_gap),
        ):
            add(row.case, "prediction", metric, row.method, n, row.planned, gap, "direct")
            if row.method == "grouped":
                add(row.case, "prediction", metric, "direct", n, row.planned, 0.0, "direct")
    for row in attribution.itertuples():
        add(
            row.case, "credit", row.score, "owen", row.n, row.planned, row.median_abs_gap, "shapley"
        )
        add(row.case, "credit", row.score, "shapley", row.n, row.planned, 0.0, "shapley")
    return pd.DataFrame(records)


def comparison_tables(rows: list[dict], blocks: Blocks) -> dict[str, pd.DataFrame]:
    groups = load_groups()
    tables = grouped_tables(rows, blocks, groups)
    tables.update(attribution_tables(rows, blocks, groups))
    tables["required_prompts"] = _requirements(rows, groups)
    tables["cost_error"] = _cost_errors(
        tables["required_prompts"],
        tables["grouped_summary"],
        tables["attribution_summary"],
        len(blocks),
    )
    return tables
