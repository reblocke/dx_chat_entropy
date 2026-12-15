"""Protect the reviewed set of prompts and the local report interface."""

import hashlib
from collections import Counter
from itertools import combinations

import pandas as pd

from dx_chat_entropy.compound.collect import collect, load_blocks
from dx_chat_entropy.compound.design import PILOT_SHA256, build_manifest, manifest_bytes
from dx_chat_entropy.compound.report import write_report
from dx_chat_entropy.feedback.storage import load_json_object


def test_manifest_structure_and_fixed_parent():
    rows = build_manifest()
    assert hashlib.sha256(manifest_bytes(rows)).hexdigest() == PILOT_SHA256
    index = {r["id"]: r for r in rows}
    assert len(index) == len(rows) == 102
    assert Counter(r["arm"] for r in rows) == {
        "grid": 80,
        "parent": 1,
        "serial": 12,
        "reverse": 3,
        "duplicate": 3,
        "entailment": 3,
    }
    assert len([r for r in rows if r["continue_from"]]) == 6
    for case, ids in (("C", "12345"), ("T", "12345"), ("S", "1234")):
        for k in range(len(ids) + 1):
            for seq in combinations(ids, k):
                row = index[f"grid-{case}-{''.join(seq) or '0'}"]
                assert row["feature_order"] == list(seq)
                assert row["fixed_weight_loss"] == (case == "S")
                assert ("She reports weight loss." in row["user"]) == (case == "S")
        for order in ("12", "21"):
            followup = index[f"serial-{case}-{order}"]
            assert followup["continue_from"] == f"serial-{case}-{order[0]}"
            assert followup["system"] is None
            assert followup["feature_order"] == list(order)
        assert (
            index[f"reverse-{case}-21"]["source_rows"]
            == index[f"grid-{case}-12"]["source_rows"][::-1]
        )
    assert "weight loss" not in index["parent-S-bare"]["user"]


def test_report_after_offline_replay(tmp_path, monkeypatch):
    rows = build_manifest()
    collect(rows, tmp_path, model="synthetic", repeats=1, seed=42, live=False, max_calls=102)
    blocks = load_blocks(rows, tmp_path)
    meta = load_json_object(tmp_path / "collection.json")
    monkeypatch.setattr("dx_chat_entropy.compound.report.render_figures", lambda *a, **kw: None)
    # One missing baseline prevents only this case's paired comparison.
    del blocks[1]["grid-C-0"]
    write_report(tmp_path, rows, blocks, meta)
    report = (tmp_path / "report.md").read_text()
    assert "SYNTHETIC" in report and "101/102" in report
    assert "| C | 0 | NA | NA | NA | NA |" in report
    assert len(list(tmp_path.glob("*.csv"))) == 20
    assert "35" in report and "51 histories spanning" in report
    assert "fig4_cost_error.png" in report and "fig5_attribution.png" in report
    assert pd.read_csv(tmp_path / "attribution.csv").n_blocks.sum() == 27
    assert pd.read_csv(tmp_path / "grouped_summary.csv").n_tv.sum() == 2 * (21 + 9)
    assert pd.read_csv(tmp_path / "quality.csv").valid.sum() == 101
    frame = pd.read_csv(tmp_path / "primary.csv")
    assert frame.planned.sum() == 152
    assert frame.n.sum() == 87
