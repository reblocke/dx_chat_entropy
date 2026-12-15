"""Compare subset-weighted credits with explicit order enumeration and known games."""

from itertools import permutations
from math import log2

import pandas as pd
import pytest

from dx_chat_entropy.compound.attribution import attribution_tables
from dx_chat_entropy.compound.design import build_manifest

GROUPS = {"C": ("123", "45"), "T": ("123", "45"), "S": ("14", "23")}


@pytest.fixture(scope="module")
def grid():
    return build_manifest()


def _block(grid, interaction=3, shift=0):
    data = {}
    for row in grid:
        if row["arm"] != "grid":
            continue
        subset = set(row["feature_order"])
        # Features 1, 2 and 4 include two members of one group and one of the other.
        value = interaction * (set("124") <= subset) + shift * ("4" in subset)
        odds = 2**value
        a, b = row["contrast"]
        data[row["id"]] = {a: odds / (1 + odds), b: 1 / (1 + odds)}
    return data


def test_three_way_interaction_efficiency_and_reversal(grid):
    result = attribution_tables(grid, {1: _block(grid, shift=-1.25)}, GROUPS)
    rows = result["attribution_by_block"]
    assert len(rows) == 14 * 3
    assert rows.shapley_residual.abs().max() < 1e-12
    assert rows.owen_residual.abs().max() < 1e-12
    features = result["attribution"].query("case == 'C' & score == 'log2_lr'").set_index("feature")
    assert features.mean_shapley.to_list() == pytest.approx([1, 1, 0, -0.25, 0])
    assert features.mean_owen.to_list() == pytest.approx([0.75, 0.75, 0, 0.25, 0])
    assert features.loc["4", "reversal"] == 1
    assert pd.isna(features.loc["5", "reversal"])
    s = result["attribution_summary"].query("case == 'C' & score == 'log2_lr'").iloc[0]
    assert s.n == s.planned == 5
    assert s.n_directional == 3 and s.n_reversals == 1
    assert s.median_abs_gap == pytest.approx(0.25)
    assert s.max_abs_gap == pytest.approx(0.5)
    assert pd.isna(s.median_sd_gap)


def test_sperle_fixed_parent_and_exhaustive_permutation_reference(grid):
    block = _block(grid)
    block["grid-S-0"] = {"D2": 0.25, "D6": 0.75}
    block["parent-S-bare"] = {"D2": 0.01, "D6": 0.99}
    estimates = attribution_tables(grid, {1: block}, GROUPS)["attribution_by_block"]
    rows = estimates.query("case == 'S'").set_index(["score", "feature"])
    assert len(rows) == 4 * 3

    # Unequal baseline probabilities distinguish entropy reduction from KL divergence.
    def entropy(p):
        return -p * log2(p) - (1 - p) * log2(1 - p)

    def score(subset):
        p = block["grid-S-" + ("".join(sorted(subset)) or "0")]["D2"]
        return {
            "dh": entropy(0.25) - entropy(p),
            "kl": p * log2(p / 0.25) + (1 - p) * log2((1 - p) / 0.75),
            "log2_lr": log2(3 * p / (1 - p)),
        }

    orders = list(permutations("1234"))
    grouped = [order for order in orders if set(order[:2]) in (set("14"), set("23"))]
    assert len(grouped) == 8
    for method, paths in (("shapley", orders), ("owen", grouped)):
        for (metric, f), row in rows.iterrows():
            deltas = []
            for path in paths:
                j = path.index(f)
                deltas.append(score(path[: j + 1])[metric] - score(path[:j])[metric])
            assert row[method] == pytest.approx(sum(deltas) / len(paths))


def test_signed_averaging_and_missing_unrestricted_state(grid):
    blocks = {1: _block(grid), 2: _block(grid, -3), 3: _block(grid, 9)}
    del blocks[3]["grid-C-14"]  # Both groups are partially present, unnecessary for Owen.
    result = attribution_tables(grid, blocks, GROUPS)
    row = result["attribution"].query("case == 'C' & score == 'log2_lr' & feature == '4'").iloc[0]
    assert row.n_blocks == row.n_shapley == 2
    assert row.n_owen == row.planned_blocks == 3
    assert row.mean_owen == pytest.approx(0)
    assert row.abs_mean_gap == pytest.approx(0)
    assert row.sd_gap == pytest.approx(0.5**0.5)
    third = result["attribution_by_block"].query("case == 'C' & block == 3")
    assert third.shapley.isna().all() and third.owen.notna().all()
    assert third.owen_residual.abs().max() < 1e-12


def test_undefined_scores_are_separate_and_no_order_reweighting(grid):
    block = _block(grid)
    block["grid-C-1"] = {"D1": 0, "D7": 1}
    block["grid-T-0"] = {"D1": 0, "D4": 1}
    del block["grid-S-0"]
    result = attribution_tables(grid, {1: block}, GROUPS)
    s = result["attribution_summary"].set_index(["case", "score"])
    assert s.loc[("C", "log2_lr"), "n"] == 0
    assert s.loc[("C", "dh"), "n"] == s.loc[("C", "kl"), "n"] == 5
    assert s.loc[("T", "kl"), "n"] == 0
    assert s.loc[("T", "dh"), "n"] == 5
    assert s.loc["S", "n"].sum() == 0
    assert s.loc["S", "median_abs_gap"].isna().all()
