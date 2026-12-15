from math import log2

import pandas as pd
import pytest

from dx_chat_entropy.compound.analysis import analyze
from dx_chat_entropy.compound.design import build_manifest


@pytest.fixture(scope="module")
def manifest():
    return build_manifest()


def _p(odds):
    # Two-category fixture using Carter's nominated contrast.
    return {"D1": odds / (1 + odds), "D7": 1 / (1 + odds)}


def test_pair_example_uses_multiclass_weights_and_pair_counts_once(manifest):
    p = {"grid-C-" + k: _p(v) for k, v in zip("012", (0.5, 2, 1.5), strict=True)}
    p["grid-C-12"] = _p(3)
    tables = analyze(manifest, {1: p})
    effects = tables["edges"].query("case == 'C' & features == '12'")
    assert effects.mean_r.tolist() == pytest.approx([-1, -1])
    kept = effects[effects.include].iloc[0]
    assert kept.added == "2"
    assert kept.mean_marginal == pytest.approx(log2(3))
    assert kept.mean_conditional == pytest.approx(log2(1.5))
    assert pd.isna(kept.sd_r)
    result = tables["sets"].query("case == 'C' & features == '12'").iloc[0]
    assert result.mean_D == pytest.approx(-1)
    assert result.mean_tv == pytest.approx(6 / 7 - 3 / 4)
    assert result.mean_pp == pytest.approx(-100 * result.mean_tv)
    assert result.mean_switch == 0
    assert result.mean_kl_joint == pytest.approx(0.75 * log2(9 / 4) + 0.25 * log2(3 / 8))
    assert result.mean_dh_gap == pytest.approx(result.mean_dh_joint - result.mean_dh_nb)
    summary = tables["primary"].set_index(["case", "size"]).loc[("C", 2)]
    assert summary.n == 1
    assert summary.planned == 10
    assert summary.median_fold == pytest.approx(2)


def test_exact_additivity_full_grid_and_normalization(manifest):
    block = {}
    for record in manifest:
        if record["arm"] == "grid":
            n = len(record["feature_order"])
            x, y = record["contrast"]
            # Independent equal-weight evidence across three categories with unequal priors.
            w = {x: 4 * 1.5**n, y: 2 * 0.75**n, "D3": 1}
            block[record["id"]] = {k: v / sum(w.values()) for k, v in w.items()}
    tables = analyze(manifest, {1: block, 2: block})
    assert len(tables["edges"]) == 178
    assert len(tables["sets"]) == 63
    assert len(tables["controls"]) == 17
    assert len(tables["posteriors"]) == 489 * 2
    assert tables["primary"].n.sum() == 152
    assert tables["primary"].median_abs_r.max() < 1e-12
    assert tables["edges"].abs_mean_r.max() < 1e-12
    assert tables["sets"].mean_tv.max() < 1e-12
    assert tables["sets"].mean_D.abs().max() < 1e-12


def test_repeat_noise_and_missing_block_preserve_denominators(manifest):
    base = {"grid-C-" + k: _p(1) for k in ("0", "1", "2")}
    blocks = {i: {**base, "grid-C-12": _p(v)} for i, v in enumerate((2, 0.5), 1)}
    summary = analyze(manifest, blocks)["primary"].set_index(["case", "size"]).loc[("C", 2)]
    assert summary.median_abs_r == pytest.approx(0)
    assert summary.adjusted_ms == pytest.approx(-1)
    assert summary.mean_repeat_variance == pytest.approx(2)
    tables = analyze(manifest, {**blocks, 3: {}})
    assert tables["primary"].n.sum() == 0
    assert tables["edges"].n_blocks.max() == 2
    assert tables["impact"].n.sum() == 1
    assert tables["impact"].planned.sum() == 63


def test_zero_handling_ties_and_unrelated_zero(manifest):
    block = {"grid-C-" + k: _p(1) for k in ("0", "1", "2", "12")}
    block["grid-C-1"] = _p(0)
    result = analyze(manifest, {1: block})["sets"].query("case=='C' & features=='12'").iloc[0]
    assert pd.isna(result.mean_D)
    assert result.mean_tv == pytest.approx(0.5)
    assert result.mean_kl_nb == pytest.approx(1)
    assert result.n_switch == 0  # Tied joint leader.
    block["grid-C-1"] = _p(2)
    # Keep all classes present in each response.
    for p in block.values():
        p.update({"D3": 0.0})
    t = analyze(manifest, {1: block})
    assert t["primary"].n.sum() == 1  # Nominated pair still observed.
    assert t["posteriors"].p_nb.isna().all()
    assert t["impact"].n.sum() == 0  # Full differential needs positive baseline.


def test_controls_independent_turns_and_parent(manifest):
    block = {
        "serial-C-1": _p(2),
        "serial-C-12": _p(8),
        "serial-C-21": _p(4),
        "grid-C-1": _p(1),
        "grid-C-12": _p(16),
        "reverse-C-21": _p(2),
        "duplicate-C-X": _p(3),
        "duplicate-C-XY": _p(3),
        "entailment-C-P": _p(2),
        "entailment-C-PL": _p(2),
        "entailment-C-L": _p(1),
        "parent-S-bare": {"D2": 1 / 3, "D6": 2 / 3},
        "grid-S-0": {"D2": 2 / 3, "D6": 1 / 3},
    }
    f = analyze(manifest, {1: block})["controls"].set_index(["case", "comparison"])
    assert f.loc[("C", "serial_vs_joint_12"), "mean_delta"] == pytest.approx(-1)
    assert f.loc[("C", "serial_vs_joint_12"), "mean_increment_gap"] == pytest.approx(-2)
    assert f.loc[("C", "serial_order"), "mean_delta"] == pytest.approx(1)
    assert f.loc[("C", "joint_order"), "mean_delta"] == pytest.approx(3)
    assert f.loc[("C", "duplicate_Y_after_X"), "mean_delta"] == 0
    assert f.loc[("C", "location_after_pressure"), "mean_delta"] == 0
    assert f.loc[("C", "pressure_after_location"), "mean_delta"] == pytest.approx(1)
    assert f.loc[("S", "weight_loss"), "mean_delta"] == pytest.approx(2)


def test_reversal_is_directional_and_posteriors_preserve_baseline(manifest):
    data = {"grid-C-0": _p(1), "grid-C-1": _p(4), "grid-C-2": _p(2), "grid-C-12": _p(3)}
    tables = analyze(manifest, {1: data})
    edges = tables["edges"].query("case == 'C' & features == '12'").set_index("added")
    primary = tables["primary"].query("case == 'C' & size == 2").iloc[0]
    assert (primary.n, primary.n_reversals, primary.n_directional) == (1, 1, 2)
    assert edges.loc["2", "reversal"] == 1
    assert edges.loc["1", "reversal"] == 0
    row = tables["posteriors"].query("case=='C' & features=='12' & diagnosis=='D1'").iloc[0]
    assert row.p_base == 0.5
    assert row.p_joint == pytest.approx(0.75)
    assert row.p_nb == pytest.approx(8 / 9)
    assert row.gap_pp == pytest.approx(100 * (0.75 - 8 / 9))
