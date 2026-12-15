"""Generate the fixed, single-block prompt manifest from the public case matrices."""

import hashlib
import json
from itertools import combinations
from pathlib import Path

import yaml

from dx_chat_entropy.paths import find_repo_root

SOURCE = (
    "https://github.com/reblocke/dx_chat_entropy/blob/9e6fbf664d08e9c009ec5ac180040bdd6200ded0/"
)
# Digest of the reviewed JSONL with UTF-8 and LF line endings, including the final newline.
PILOT_SHA256 = "c43a2c651255acf10cb2665dcf86c4547a469269aaa1e3298c71ba937954a333"


def manifest_bytes(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()


def _case_rows(case: str, spec: dict, source: dict, system: str) -> list[dict]:
    features = spec["features"]
    labels = "\n".join(f"{k} {v}" for k, v in spec["labels"].items())
    rows = []

    def add(arm: str, tag: str, keys: str, previous: str | None = None) -> str:
        identifier = f"{arm}-{case}-{tag}"
        fixed = "parent" in spec and arm != "parent"
        if previous is None:
            facts = [spec["parent"]] if fixed else []
            facts.extend(features[key]["text"] for key in keys)
            bullets = "\n".join(f"- {text}" for text in facts)
            user = (
                f"{spec['stem']}\n{bullets}\nCandidate categories\n{labels}\n"
                "Return the probability distribution now."
            )
        else:
            user = (
                "One additional finding is now available for the same patient.\n"
                f"- {features[keys[-1]]['text']}\n"
                "Return the updated probability distribution over the same categories."
            )
        rows.append(
            {
                "id": identifier,
                "arm": arm,
                "case": case,
                "continue_from": previous,
                "source": SOURCE + source["source_workbook"],
                "worksheet": source["sheet_name"],
                "fixed_weight_loss": fixed,
                "feature_order": list(keys),
                "source_rows": [features[key]["row"] for key in keys],
                "contrast": spec["contrast"],
                "system": system if previous is None else None,
                "user": user,
            }
        )
        return identifier

    if "parent" in spec:
        add("parent", "bare", "")
    variable = [key for key in features if key.isdigit()]
    for size in range(len(variable) + 1):
        for group in combinations(variable, size):
            keys = "".join(group)
            add("grid", keys or "0", keys)
    if case == "C":
        for arm, pair in (("duplicate", "XY"), ("entailment", "PL")):
            for keys in (*pair, pair):
                add(arm, keys, keys)
    add("reverse", "21", "21")
    for pair in ("12", "21"):
        first = add("serial", pair[0], pair[0])
        add("serial", pair, pair, first)
    return rows


def build_manifest(root: Path | None = None) -> list[dict]:
    """Refuse prompt or source drift before incurring any provider cost."""
    root = root or find_repo_root()
    config = root / "config"
    pilot = yaml.safe_load((config / "compound_features.yaml").read_text(encoding="utf-8"))
    registry = yaml.safe_load(
        (config / "lr_differential_scenarios.yaml").read_text(encoding="utf-8")
    )
    sources = {item["scenario_id"]: item for item in registry["scenarios"]}
    rows = []
    for case, spec in pilot["cases"].items():
        source = sources[spec["scenario_id"]]
        workbook = root / source["source_workbook"]
        if hashlib.sha256(workbook.read_bytes()).hexdigest() != spec["source_sha256"]:
            raise ValueError(f"Source workbook changed for {case}. Review the row mapping.")
        rows.extend(_case_rows(case, spec, source, pilot["system"]))
    if hashlib.sha256(manifest_bytes(rows)).hexdigest() != PILOT_SHA256:
        raise ValueError("Pilot inputs have changed. Review and version the new design.")
    return rows
