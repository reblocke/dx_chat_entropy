"""Offline collection tests, including a recording double for the paid interface."""

import json
from types import SimpleNamespace

import pytest

from dx_chat_entropy.compound import collect as collector
from dx_chat_entropy.compound.design import build_manifest

OPTIONS = dict(model="synthetic", repeats=2, seed=42, live=False)
LIVE = dict(model="model", repeats=1, seed=42, live=True)


@pytest.mark.parametrize(
    "raw",
    [
        '{"D1":0.1,"D2":0.8}',
        '{"D1":-0.01,"D2":1.01}',
        '{"D1":1,"D2":0,"extra":0}',
        '{"D1":1,"D1":1,"D2":0}',
        '{"D1":1,"D2":NaN}',
        '{"D1":true,"D2":0}',
        '{"D1":"1","D2":0}',
        '{"D1":1}',
        "[]",
    ],
)
def test_reject_invalid_probabilities(raw):
    with pytest.raises(ValueError):
        collector._probabilities(raw, ["D1", "D2"])


def test_tolerance_and_zero():
    assert collector._probabilities('{"D1":0.999,"D2":0}', ["D1", "D2"]) == {"D1": 1, "D2": 0}


def test_smoke_resume_and_replay(tmp_path):
    manifest = build_manifest()
    with pytest.raises(RuntimeError, match="cap"):
        collector.collect(manifest, tmp_path, max_calls=3, **OPTIONS)
    with pytest.raises(ValueError, match="Incomplete"):
        collector.load_blocks(manifest, tmp_path)
    with pytest.raises(ValueError, match="mismatch"):
        collector.collect(manifest[:-1], tmp_path, max_calls=204, **OPTIONS)
    collector.collect(manifest, tmp_path, max_calls=204, **OPTIONS)
    collector.collect(manifest, tmp_path, max_calls=204, **OPTIONS)
    blocks = collector.load_blocks(manifest, tmp_path)
    assert len(blocks[1]) == len(blocks[2]) == 102
    assert len(list((tmp_path / "attempts").glob("*.json"))) == 204
    assert blocks[1]["grid-C-0"] != blocks[2]["grid-C-0"]
    (tmp_path / "attempts" / "000204.json").unlink()
    with pytest.raises(ValueError, match="count mismatch"):
        collector.collect(manifest, tmp_path, max_calls=204, **OPTIONS)


@pytest.fixture
def recording(monkeypatch):
    calls = []
    output = []

    def create(**kwargs):
        calls.append(kwargs)
        item = output.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(
            id="chatcmpl-unit",
            model="pinned",
            usage=None,
            choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=item))],
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)), close=lambda: None
    )
    monkeypatch.setattr(collector, "_open_client", lambda: client)
    monkeypatch.setenv("CONFIRM_PAID_RUN", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "unit-value")
    return calls, output


def test_guard_and_redacted_failure(tmp_path, recording, monkeypatch):
    calls, output = recording
    manifest = build_manifest()[:1]
    monkeypatch.delenv("CONFIRM_PAID_RUN")
    with pytest.raises(ValueError, match="CONFIRM"):
        collector.collect(manifest, tmp_path, max_calls=1, **LIVE)
    assert calls == []
    monkeypatch.setenv("CONFIRM_PAID_RUN", "1")
    output.append(RuntimeError("private error detail"))
    with pytest.raises(RuntimeError, match="Provider error"):
        collector.collect(manifest, tmp_path, max_calls=1, **LIVE)
    assert "private error" not in (tmp_path / "attempts" / "000001.json").read_text()
    with pytest.raises(RuntimeError, match="cap"):
        collector.collect(manifest, tmp_path, max_calls=1, **LIVE)
    assert len(calls) == 1


def test_serial_history_and_retries(tmp_path, recording):
    calls, output = recording
    manifest = [r for r in build_manifest() if r["id"] in {"serial-C-1", "serial-C-12"}]
    answer = json.dumps({f"D{i}": 0.125 for i in range(1, 9)}, indent=2)
    output.extend(["invalid", answer, answer])
    with pytest.raises(RuntimeError, match="cap"):
        collector.collect(manifest, tmp_path, max_calls=2, **LIVE)
    collector.collect(manifest, tmp_path, max_calls=3, **LIVE)
    assert len(calls) == 3 and calls[0] == calls[1]
    assert calls[0]["messages"] == [
        {"role": "system", "content": manifest[0]["system"]},
        {"role": "user", "content": manifest[0]["user"]},
    ]
    assert calls[2]["messages"] == [
        *calls[1]["messages"],
        {"role": "assistant", "content": answer},
        {"role": "user", "content": manifest[1]["user"]},
    ]
    assert set(collector.load_blocks(manifest, tmp_path)[1]) == {"serial-C-1", "serial-C-12"}


def test_failed_first_turn_blocks_followup(tmp_path, recording):
    calls, output = recording
    manifest = [r for r in build_manifest() if r["id"] in {"serial-C-1", "serial-C-12"}]
    output.extend(["bad", "bad"])
    collector.collect(manifest, tmp_path, max_calls=3, **LIVE)
    assert collector.load_blocks(manifest, tmp_path) == {1: {}}
    assert len(calls) == 2


def test_explicit_effort_replay_and_lifetime_cap(tmp_path, recording):
    calls, output = recording
    rows = build_manifest()[:1]
    config = dict(**LIVE, reasoning_effort="medium", max_calls=2)
    answer = json.dumps({f"D{i}": 0.125 for i in range(1, 9)})
    output.extend([TimeoutError(), answer])
    with pytest.raises(RuntimeError, match="Provider error"):
        collector.collect(rows, tmp_path, **config)
    for override in ({"reasoning_effort": "low"}, {"reasoning_effort": None}, {"max_calls": 3}):
        with pytest.raises(ValueError, match="mismatch"):
            collector.collect(rows, tmp_path, **(config | override))
    assert len(calls) == 1
    collector.collect(rows, tmp_path, **config)
    assert calls[0] == calls[1]
    assert calls[0]["reasoning_effort"] == "medium"
    assert set(collector.load_blocks(rows, tmp_path)[1]) == {rows[0]["id"]}
    collector.collect(rows, tmp_path, **config)
    assert len(calls) == 2


def test_effort_run_never_sends_after_cap(tmp_path, recording):
    calls, output = recording
    rows = build_manifest()[:1]
    output.append("invalid")
    for _ in range(2):
        with pytest.raises(RuntimeError, match="cap"):
            collector.collect(rows, tmp_path, **LIVE, reasoning_effort="medium", max_calls=1)
    assert len(calls) == 1


def test_nested_token_usage():
    usage = {
        "prompt_tokens": 70,
        "completion_tokens": 90,
        "total_tokens": 160,
        "prompt_tokens_details": {"cached_tokens": 40},
        "completion_tokens_details": {"reasoning_tokens": 60},
    }
    response = SimpleNamespace(
        id="chatcmpl-unit",
        model="model",
        usage=SimpleNamespace(model_dump=lambda: usage),
        choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="{}"))],
    )
    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: response))
    )
    record = collector._request(client, "model", [], collector.SETTINGS)
    assert record["usage"] == {
        "prompt_tokens": 70,
        "completion_tokens": 90,
        "total_tokens": 160,
        "cached_tokens": 40,
        "reasoning_tokens": 60,
    }
