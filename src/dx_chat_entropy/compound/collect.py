"""Collect or replay isolated compound-feature prompts. Each reservation costs one call."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dx_chat_entropy.compound.design import manifest_bytes
from dx_chat_entropy.feedback.storage import (
    atomic_write_json,
    load_json_object,
    sanitize_provider_response_id,
    sanitize_token_usage,
    sha256_json,
)

EFFORTS = ("low", "medium", "high", "xhigh", "max")
SETTINGS = {"response_format": {"type": "json_object"}, "store": False}
Blocks = dict[int, dict[str, dict[str, float]]]


def _unique_object(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate diagnosis ID")
    return result


def _probabilities(raw: str, ids: list[str]) -> dict[str, float]:
    """Keep explicit zeros. Reject booleans, duplicate keys, and nonfinite values."""
    try:
        p = json.loads(raw, parse_float=Decimal, object_pairs_hook=_unique_object)
        if not isinstance(p, dict) or set(p) != set(ids):
            raise ValueError("Wrong diagnosis IDs")
        for v in p.values():
            if type(v) not in (int, Decimal) or not 0 <= v <= 1 or (v and not float(v)):
                raise ValueError("Invalid probability")
        total = sum(p.values(), Decimal(0))
        if abs(total - 1) > Decimal("0.001"):
            raise ValueError("Invalid probability sum")
        return {k: float(p[k] / total) for k in ids}
    except (InvalidOperation, RecursionError) as exc:
        raise ValueError("Invalid probability JSON") from exc


def _synthetic(row: dict, ids: list[str], seed: int, block: int) -> dict:
    """Invent softmax scores with repeat noise and interactions. Never read case priors."""
    rng = random.Random(f"{seed}:{block}:{row['id']}")
    case = row["case"]
    features = row["feature_order"]
    if row["arm"] == "duplicate":
        features = ["X"]
    if "P" in features:
        features = ["P"]
    scores = {}
    for key in ids:

        def effect(tag: str, key: str = key) -> float:
            return random.Random(f"{case}:{key}:{tag}").uniform(-1, 1)

        value = effect("base") + sum(effect(f) for f in features)
        if row["fixed_weight_loss"]:
            value += effect("weight")
        if "1" in features and "2" in features:
            value += 1.4 * effect("pair")
            if row["continue_from"]:
                value += 0.4 * effect("serial")
            if features[0] == "2":
                value += 0.2 * effect("reverse")
        scores[key] = math.exp(value + rng.gauss(0, 0.06))
    total = sum(scores.values())
    return {
        "raw": json.dumps({k: v / total for k, v in scores.items()}),
        "model": "synthetic",
        "usage": {},
        "finish": "stop",
    }


def _open_client():
    from openai import OpenAI

    return OpenAI(max_retries=0, timeout=120.0)


def _request(client, model: str, messages: list[dict], settings: dict) -> dict:
    response = client.chat.completions.create(model=model, messages=messages, **settings)
    choice = response.choices[0]
    usage = response.usage.model_dump() if response.usage else {}
    for kind, key in (("prompt", "cached_tokens"), ("completion", "reasoning_tokens")):
        usage[key] = (usage.get(f"{kind}_tokens_details") or {}).get(key)
    return {
        "model": response.model,
        "raw": choice.message.content or "",
        "finish": choice.finish_reason,
        "response_id": sanitize_provider_response_id(response.id),
        "usage": sanitize_token_usage(usage),
    }


def _schedule(manifest: list[dict], meta: dict):
    roots = [p for p in manifest if p["continue_from"] is None]
    children = {p["continue_from"]: p for p in manifest if p["continue_from"] is not None}
    if (
        not roots
        or len({p["id"] for p in manifest}) != len(manifest)
        or len(roots) + len(children) != len(manifest)
        or not children.keys() <= {p["id"] for p in roots}
    ):
        raise ValueError("Invalid prompt IDs or serial dependencies")
    rng = random.Random(meta["seed"])
    for block in range(1, meta["repeats"] + 1):
        for first in rng.sample(roots, len(roots)):
            ids = re.findall(r"^(D\d+) ", first["user"], re.MULTILINE)
            if not ids or len(ids) != len(set(ids)):
                raise ValueError("Invalid category list")
            yield block, first, children.get(first["id"]), ids


def _checked(record: dict) -> dict:
    return {**record, "sha256": sha256_json(record)}


def _read(path: Path) -> dict:
    record = load_json_object(path)
    if record.pop("sha256", None) != sha256_json(record):
        raise ValueError(f"Damaged collection record: {path.name}")
    return record


def _validate(record: dict, ids: list[str]) -> dict | None:
    try:
        if record["finish"] == "stop":
            return _probabilities(record["raw"], ids)
    except ValueError:
        pass
    return None


def _process(manifest: list[dict], folder: Path, meta: dict, cap: int | None, client) -> Blocks:
    """Replay in the original order. Only an explicit cap permits new reservations."""
    signature = sha256_json(meta)
    blocks: Blocks = {b: {} for b in range(1, meta["repeats"] + 1)}
    attempts = folder / "attempts"
    existing = sorted(attempts.glob("*.json"))
    if [p.stem for p in existing] != [f"{i + 1:06d}" for i in range(len(existing))]:
        raise ValueError("Missing or unexpected attempt files")
    counter = folder / "attempt_count.json"
    if _read(counter) != {"signature": signature, "count": len(existing)}:
        raise ValueError("Attempt count mismatch. Review ledger before resuming.")
    number = 0
    resolved_model = None

    def obtain(row: dict, block: int, ids: list[str], messages: list) -> str | None:
        nonlocal number, resolved_model
        invalid = 0
        while invalid < 2:
            number += 1
            key = {
                "signature": signature,
                "attempt": number,
                "block": block,
                "id": row["id"],
                "messages_sha256": sha256_json(messages),
            }
            if number <= len(existing):
                record = _read(existing[number - 1])
                if not key.items() <= record.items():
                    raise ValueError("Attempt belongs to another request or sequence")
                if record["status"] in {"reserved", "error"}:
                    continue
            else:
                if cap is None:
                    raise ValueError("Incomplete collection, resume before analysis")
                if number > cap:
                    raise RuntimeError(f"Lifetime call cap {cap} reached. No further request sent.")
                path = attempts / f"{number:06d}.json"
                record = {
                    **key,
                    "status": "reserved",
                    "started_at": datetime.now(UTC).isoformat(),
                    "max_calls": cap,
                }
                atomic_write_json(path, _checked(record))
                atomic_write_json(counter, _checked({"signature": signature, "count": number}))
                try:
                    if meta["live"]:
                        record.update(_request(client, meta["model"], messages, meta["settings"]))
                    else:
                        record.update(_synthetic(row, ids, meta["seed"], block))
                except Exception as exc:
                    record.update(
                        status="error",
                        error=type(exc).__name__,
                        finished_at=datetime.now(UTC).isoformat(),
                    )
                    atomic_write_json(path, _checked(record))
                    raise RuntimeError(
                        f"Provider error on attempt {number}: {type(exc).__name__}"
                    ) from None
                p = _validate(record, ids)
                record.update(
                    status="valid" if p else "invalid",
                    finished_at=datetime.now(UTC).isoformat(),
                    zero_keys=[k for k in p or {} if p[k] == 0],
                )
                atomic_write_json(path, _checked(record))
            if resolved_model is None:
                resolved_model = record["model"]
            if record["model"] != resolved_model:
                raise ValueError("Provider changed the resolved model within this run")
            p = _validate(record, ids)
            if record["status"] != ("valid" if p else "invalid"):
                raise ValueError("Stored response validation does not match status")
            if p:
                blocks[block][row["id"]] = p
                return record["raw"]
            invalid += 1
        return None

    for block, first, child, ids in _schedule(manifest, meta):
        messages = [
            {"role": "system", "content": first["system"]},
            {"role": "user", "content": first["user"]},
        ]
        raw = obtain(first, block, ids, messages)
        if child and raw is not None:
            messages = [
                *messages,
                {"role": "assistant", "content": raw},
                {"role": "user", "content": child["user"]},
            ]
            obtain(child, block, ids, messages)
    if number < len(existing):
        raise ValueError("Unmatched attempts at end of collection")
    return blocks


def _identity(
    manifest: list[dict], run_dir: Path, *, reasoning_effort=None, max_calls=None, **settings
) -> dict:
    # Preserve the original identity for historical collections and provider defaults.
    request = SETTINGS.copy()
    if reasoning_effort is not None:
        if (
            not settings["live"]
            or reasoning_effort not in EFFORTS
            or type(max_calls) is not int
            or max_calls < 1
        ):
            raise ValueError("Invalid live reasoning effort or attempt cap")
        request["reasoning_effort"] = reasoning_effort
        settings["max_calls"] = max_calls
    return {
        "version": 1,
        "run_id": run_dir.name,
        "manifest_sha256": hashlib.sha256(manifest_bytes(manifest)).hexdigest(),
        "settings": request,
        **settings,
    }


def collect(
    manifest: list[dict],
    run_dir: Path,
    *,
    model: str,
    repeats: int,
    seed: int,
    live: bool,
    max_calls: int,
    reasoning_effort: str | None = None,
) -> None:
    """Use a single local writer. Re-running resumes against an absolute attempt cap."""
    if (
        type(repeats) is not int
        or repeats < 1
        or type(max_calls) is not int
        or max_calls < 1
        or type(seed) is not int
        or type(live) is not bool
        or not model.strip()
    ):
        raise ValueError("Invalid collection arguments, use positive repeats and max_calls")
    if live and (os.getenv("CONFIRM_PAID_RUN") != "1" or not os.getenv("OPENAI_API_KEY")):
        raise ValueError("Live mode requires CONFIRM_PAID_RUN=1 and OPENAI_API_KEY")
    config = _identity(
        manifest,
        run_dir,
        model=model,
        repeats=repeats,
        seed=seed,
        live=live,
        reasoning_effort=reasoning_effort,
        max_calls=max_calls,
    )
    run_dir.mkdir(exist_ok=True, parents=True)
    # SQLite's process lock releases automatically even after a terminated run.
    with closing(sqlite3.connect(run_dir / "writer.lock", timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        path = run_dir / "collection.json"
        if path.exists():
            if _read(path) != config or not (run_dir / "attempts").is_dir():
                raise ValueError("Run configuration mismatch or missing attempts directory")
        else:
            (run_dir / "attempts").mkdir()
            atomic_write_json(path, _checked(config))
            atomic_write_json(
                run_dir / "attempt_count.json",
                _checked({"signature": sha256_json(config), "count": 0}),
            )
        if live:
            with closing(_open_client()) as client:
                _process(manifest, run_dir, config, max_calls, client)
        else:
            _process(manifest, run_dir, config, max_calls, None)


def load_blocks(manifest: list[dict], run_dir: Path) -> Blocks:
    """Replay without a provider. Omit exhausted invalid rows and blocked children."""
    meta = _read(run_dir / "collection.json")
    settings = {k: meta[k] for k in ("live", "model", "repeats", "seed")}
    if meta != _identity(
        manifest,
        run_dir,
        reasoning_effort=meta["settings"].get("reasoning_effort"),
        max_calls=meta.get("max_calls"),
        **settings,
    ):
        raise ValueError("Stored run configuration mismatch")
    return _process(manifest, run_dir, meta, None, None)
