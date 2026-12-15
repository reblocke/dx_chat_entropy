"""Enumerate allowed prefixes directly to verify call budgets for each scoring task."""

from itertools import permutations, product

import pytest

from dx_chat_entropy.compound.comparison import comparison_tables, load_groups
from dx_chat_entropy.compound.design import build_manifest


def test_costs_match_each_methods_required_subsets():
    groups = load_groups()
    assert groups == {"C": ("123", "45"), "T": ("123", "45"), "S": ("14", "23")}
    tables = comparison_tables(build_manifest(), {1: {}, 2: {}})
    grid = tables["required_prompts"]
    assert grid.cross_group.sum() == 51 and grid.same_inputs.sum() == 16
    columns = ["singleton", "grouped", "direct", "owen", "shapley"]
    assert grid[columns].sum().tolist() == [17, 29, 54, 52, 80]
    for case, parts in groups.items():
        case_grid = grid[grid.case == case]
        prefixes = set()
        for first, second in permutations(parts):
            for a, b in product(permutations(first), permutations(second)):
                order = a + b
                for k in range(len(order) + 1):
                    prefixes.add("".join(sorted(order[:k])) or "0")
        assert {f"grid-{case}-{p}" for p in prefixes} == set(case_grid[case_grid.owen].id)
    costs = tables["cost_error"]
    assert len(costs) == 54
    assert set(costs.query("task == 'prediction'").metric) == {"log2_lr", "tv", "dh", "kl"}
    assert (costs.calls_all_blocks == 2 * costs.calls).all()
    assert not costs.n.any() and costs.median_gap.isna().all()


@pytest.mark.parametrize("parts", ["['1','13']", "['123','']", "['12']", "['12','3X']"])
def test_invalid_groups(tmp_path, parts):
    path = tmp_path / "config" / "compound_features.yaml"
    path.parent.mkdir()
    path.write_text(
        "cases:\n  X:\n    features: {'1': {}, '2': {}, '3': {}}\n    groups: " + parts + "\n"
    )
    with pytest.raises(ValueError, match="disjoint"):
        load_groups(tmp_path)
