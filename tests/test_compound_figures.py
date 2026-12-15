"""Exercise every figure with zero, single-block and unavailable estimates."""

import pytest

from dx_chat_entropy.compound.analysis import analyze
from dx_chat_entropy.compound.comparison import comparison_tables
from dx_chat_entropy.compound.design import build_manifest
from dx_chat_entropy.compound.figures import render_figures


def test_plot_files(tmp_path):
    pytest.importorskip("matplotlib")
    manifest = build_manifest()
    uniform = {f"D{i + 1}": 1 / 8 for i in range(8)}
    block = {item["id"]: uniform for item in manifest if item["case"] == "C"}
    tables = analyze(manifest, {1: block})
    tables.update(comparison_tables(manifest, {1: block}))
    render_figures(tables, tmp_path, label="SYNTHETIC · SOFTWARE TEST")
    for name in (
        "fig1_conditional_lr",
        "fig2_posterior",
        "fig3_presentation",
        "fig4_cost_error",
        "fig5_attribution",
    ):
        assert (tmp_path / f"{name}.pdf").read_bytes().startswith(b"%PDF")
        assert (tmp_path / f"{name}.png").read_bytes().startswith(b"\x89PNG")
