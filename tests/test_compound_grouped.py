"""Checks for group-level LR transport, distinct inputs and paired denominators."""

from math import sqrt

import pandas as pd
import pytest

from dx_chat_entropy.compound.design import build_manifest
from dx_chat_entropy.compound.grouped import grouped_tables

GROUPS = {"C": ("123", "45"), "T": ("123", "45"), "S": ("14", "23")}


@pytest.fixture(scope="module")
def manifest():
    return build_manifest()


def _carter(**overrides):
    odds = {"0": 2, "1": 4, "2": 4, "4": 4, "12": 4, "124": 8, **overrides}
    return {"grid-C-" + k: {"D1": x / (1 + x), "D7": 1 / (1 + x)} for k, x in odds.items()}


def test_cross_group_design_and_normalized_multiclass_posteriors(manifest):
    data = {}
    for row in manifest:
        if row["arm"] == "grid":
            weights = dict.fromkeys(row["contrast"], 1.0)
            weights["D3"] = 2.0 ** len(row["feature_order"])
            data[row["id"]] = {k: v / sum(weights.values()) for k, v in weights.items()}
    tables = grouped_tables(manifest, {1: data}, GROUPS)
    summary = tables["grouped_summary"].query("method == 'grouped'").set_index("case")
    assert summary.planned.to_dict() == {"C": 21, "S": 9, "T": 21}
    assert summary.planned_distinct.to_dict() == {"C": 15, "S": 5, "T": 15}
    assert summary.n_tv.sum() == summary.n_lr.sum() == 51
    assert len(tables["grouped_by_block"]) == 102
    sets = tables["grouped_sets"]
    assert sets.mean_tv.max() < 1e-12
    assert sets[sets.same_inputs].gain_lr.abs().max() < 1e-12
    assert sets[sets.same_inputs].gain_tv.abs().max() < 1e-12
    s = sets.query("case == 'S' and features == '124'").iloc[0]
    assert (s.part_a, s.part_b) == ("14", "2")
    p = tables["grouped_posteriors"]
    assert len(p) == 2 * (21 * 8 + 21 * 7 + 9 * 9)
    assert p.groupby(["case", "features", "method"]).p_predicted.sum().to_list() == pytest.approx(
        [1] * 102
    )


def test_within_group_redundancy_and_prior_applied_once(manifest):
    tables = grouped_tables(manifest, {1: _carter()}, GROUPS)
    sets = tables["grouped_sets"].query("case=='C' and features=='124'").set_index("method")
    # Odds are 8 for the joint and grouped estimates, 16 for the singleton estimate.
    assert sets.loc["grouped", "mean_lr"] == pytest.approx(0)
    assert sets.loc["singleton", "mean_lr"] == pytest.approx(-1)
    assert sets.loc["grouped", "mean_tv"] == pytest.approx(0)
    assert sets.loc["singleton", "mean_pp"] == pytest.approx(100 * (8 / 9 - 16 / 17))
    assert sets.loc["grouped", "mean_kl_gap"] == pytest.approx(0)
    assert sets.loc["grouped", "mean_dh_gap"] == pytest.approx(0)
    summary = tables["grouped_summary"].query("case=='C'").iloc[0]
    assert summary.n_distinct_lr == 1
    assert summary.median_gain_lr == pytest.approx(1)
    assert summary.median_gain_tv == pytest.approx(16 / 17 - 8 / 9)


def test_pairing_before_signed_means_and_metric_specific_missingness(manifest):
    first, second = _carter(**{"124": 4}), _carter(**{"124": 16})
    missing = _carter(**{"124": 100})
    del missing["grid-C-12"]  # Only singleton prediction possible.
    tables = grouped_tables(manifest, {1: first, 2: second, 3: missing}, GROUPS)
    sets = tables["grouped_sets"].query("case=='C' and features=='124'").set_index("method")
    assert sets.n_lr.tolist() == sets.n_tv.tolist() == [2, 2]
    assert sets.loc["grouped", "mean_lr"] == pytest.approx(0)
    assert sets.loc["singleton", "mean_lr"] == pytest.approx(-1)
    assert sets.loc["grouped", "sd_lr"] == pytest.approx(sqrt(2))
    assert sets.loc["grouped", "mean_tv"] == pytest.approx((16 / 17 - 4 / 5) / 2)

    zero, tied = _carter(**{"12": 0}), _carter(**{"12": 0.5})
    summary = grouped_tables(manifest, {1: zero, 2: tied}, GROUPS)["grouped_sets"]
    rows = summary.query("case=='C' and features=='124'")
    assert rows.n_lr.tolist() == [1, 1]  # One block with an undefined grouped LR.
    assert rows.n_tv.tolist() == [2, 2]
    assert rows.n_switch.tolist() == [1, 1]  # One tied grouped prediction.


def test_zero_outside_contrast_keeps_lr_only(manifest):
    data = _carter()
    for p in data.values():
        p["D3"] = 0.0
    summary = grouped_tables(manifest, {1: data}, GROUPS)["grouped_summary"]
    assert summary.n_tv.sum() == 0 and summary.n_lr.sum() == 2
    assert summary.median_tv.isna().all()
    assert pd.isna(summary.query("case=='S'").iloc[0].median_abs_lr)


def test_report_pairs_each_history_once_before_pooling():
    from dx_chat_entropy.compound.report import _paired_gains

    rows = [
        {
            "case": case,
            "method": method,
            "same_inputs": pair,
            "gain_lr": gain,
            "gain_tv": gain if case == "C" else None,
        }
        for case, pair, gain in (("C", True, 0), ("C", False, 1), ("C", False, 2), ("S", False, 10))
        for method in ("singleton", "grouped")
    ]
    gains = _paired_gains(pd.DataFrame(rows)).set_index(["case", "subset"])
    assert gains.loc[("All", "All"), "gain_lr"] == 1.5
    assert gains.loc[("All", "Distinct"), "gain_lr"] == 2
    assert gains.loc[("All", "Distinct"), "n_tv"] == 2
    assert gains.loc[("C", "All"), "planned"] == 3
