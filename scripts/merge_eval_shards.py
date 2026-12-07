#!/usr/bin/env python3
"""Merge sharded evaluation predictions with strict completeness & uniqueness checks."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def merge_shards(
    shard_paths: list[Path],
    expected_inputs_file: Path,
    out_dir: Path,
    *,
    allow_partial: bool = False,
) -> dict[str, Any]:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    expected_ids: list[str] = []
    for ln in expected_inputs_file.read_text(encoding="utf-8-sig").splitlines():
        s = ln.strip()
        if s:
            expected_ids.append(json.loads(s)["id"])
    expected_set = set(expected_ids)

    merged: dict[str, dict[str, Any]] = {}
    models_seen: set[str] = set()
    duplicates: list[str] = []
    unexpected: list[str] = []

    for sp in shard_paths:
        pred_file = sp / "predictions.jsonl" if sp.is_dir() else sp
        if not pred_file.is_file():
            raise FileNotFoundError(f"Missing predictions file: {pred_file}")
        for ln in pred_file.read_text(encoding="utf-8-sig").splitlines():
            s = ln.strip()
            if not s:
                continue
            rec = json.loads(s)
            iid = rec["id"]
            if rec.get("model"):
                models_seen.add(str(rec["model"]))
            if iid not in expected_set:
                unexpected.append(iid)
                continue
            if iid in merged:
                duplicates.append(iid)
                continue
            merged[iid] = rec

    if len(models_seen) > 1:
        raise ValueError(f"Cannot merge shards from different models: {sorted(models_seen)}")
    if duplicates:
        raise ValueError(f"Duplicate item IDs across shards: {len(duplicates)} (sample: {duplicates[:5]})")
    if unexpected:
        raise ValueError(f"Unexpected item IDs not in expected inputs: {len(unexpected)} (sample: {unexpected[:5]})")

    missing = [iid for iid in expected_ids if iid not in merged]
    if missing and not allow_partial:
        raise ValueError(f"Missing {len(missing)} item IDs across shards (sample: {missing[:5]})")

    ordered = [merged[iid] for iid in expected_ids if iid in merged]
    out_pred = out_dir / "predictions.jsonl"
    out_pred.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in ordered) + ("\n" if ordered else ""),
        encoding="utf-8",
    )

    manifest = {
        "schema": "edumathbench-shard-merge-v1",
        "merged_at": utc_now(),
        "model": next(iter(models_seen)) if models_seen else "unknown",
        "shard_count": len(shard_paths),
        "expected_items": len(expected_ids),
        "merged_items": len(ordered),
        "missing_items": len(missing),
        "complete": len(missing) == 0,
        "shards": [str(p) for p in shard_paths],
    }
    (out_dir / "merge_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge sharded predictions.jsonl with integrity verification.")
    parser.add_argument("--shard", dest="shards", action="append", required=True, help="Shard directory or predictions.jsonl (repeatable).")
    parser.add_argument("--expected-inputs", required=True, help="Full inputs JSONL to validate coverage.")
    parser.add_argument("--out-dir", required=True, help="Destination directory for merged predictions.jsonl.")
    parser.add_argument("--allow-partial", action="store_true", help="Allow incomplete merges.")
    args = parser.parse_args()

    res = merge_shards(
        [Path(s) for s in args.shards],
        Path(args.expected_inputs),
        Path(args.out_dir),
        allow_partial=args.allow_partial,
    )
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
