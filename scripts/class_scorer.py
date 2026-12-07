#!/usr/bin/env python3
"""Offline multi-metric scorer for whole-class evaluation outputs.

Reads predictions.jsonl and offline answers/*.jsonl (strictly separated from inference).
Metrics:
- single_choice: Accuracy (overall & among parsed)
- multiple_choice: Exact Set Match Accuracy + partial diagnostics (omission / over_selection)
- fill_blank: Exact Match (strict & normalized) + BLEU-1
- short_answer: Exact Match (normalized) + BLEU-1

Also exports stratified CSV (by question_type, subject, grade, modality, group),
per-item outcomes JSONL (for 11-model joint IRT analysis), and a 30-item spot-check CSV.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_text_answer(raw: str) -> str:
    """Deterministic light canonicalization for fill-blank / short-answer EM."""
    s = unicodedata.normalize("NFKC", str(raw or "")).strip()
    # Unwrap outer $...$ or \(...\) or \boxed{...}
    s = re.sub(r"\\boxed\s*\{(.*)\}", r"\1", s)
    s = re.sub(r"^\$+|\$+$", "", s).strip()
    s = re.sub(r"^\\\(|\\\)$", "", s).strip()
    # Common LaTeX cleanup
    s = s.replace("\\left", "").replace("\\right", "").replace("\\,", "").replace("\\ ", "")
    s = s.replace("\\times", "*").replace("\\cdot", "*").replace("\\div", "/")
    s = s.replace("；", ";").replace("，", ",").replace("。", "").replace("．", ".")
    # Strip trailing punctuation & collapse whitespace
    s = re.sub(r"\s+", "", s).lower()
    return s


def tokenize_for_bleu1(text: str) -> list[str]:
    """Tokenize mixed Chinese + English/math text into unigrams for BLEU-1."""
    s = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    # Split CJK chars individually, keep contiguous ASCII alphanumeric/decimal/operator words together
    return re.findall(r"[\u4e00-\u9fff]|[a-z0-9]+(?:\.[0-9]+)?|[^\s\u4e00-\u9fffa-z0-9]", s)


def compute_bleu1(prediction: str, references: list[str]) -> float:
    pred_toks = tokenize_for_bleu1(prediction)
    if not pred_toks:
        return 0.0
    ref_tok_lists = [tokenize_for_bleu1(r) for r in references if str(r).strip()]
    if not ref_tok_lists:
        return 0.0

    pred_counts = Counter(pred_toks)
    max_ref_counts: Counter[str] = Counter()
    for rtoks in ref_tok_lists:
        rc = Counter(rtoks)
        for tok, cnt in rc.items():
            if cnt > max_ref_counts[tok]:
                max_ref_counts[tok] = cnt

    clipped = sum(min(cnt, max_ref_counts[tok]) for tok, cnt in pred_counts.items())
    precision = clipped / len(pred_toks)
    if precision == 0.0:
        return 0.0

    # Closest reference length for standard BLEU brevity penalty
    c = len(pred_toks)
    r = min((len(rt) for rt in ref_tok_lists), key=lambda rl: (abs(rl - c), rl))
    bp = 1.0 if c > r else math.exp(1.0 - r / max(c, 1))
    return round(bp * precision, 6)


def load_answers_map(answers_file: Path) -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for ln in answers_file.read_text(encoding="utf-8-sig").splitlines():
        s = ln.strip()
        if not s:
            continue
        obj = json.loads(s)
        # Support both class_all_answers.jsonl (answers: [...]) and legacy v0.4_text answers (answer: "A")
        answers = obj.get("answers")
        if answers is None and isinstance(obj.get("answer"), str):
            answers = [obj["answer"]]
        qtype = obj.get("question_type") or "single_choice"
        mapping[obj["id"]] = {
            "id": obj["id"],
            "group": obj.get("group") or obj.get("source") or "default",
            "question_type": qtype,
            "answers": [str(a).strip() for a in (answers or [])],
            "subject": obj.get("subject") or obj.get("module") or "未知",
            "grade": str(obj.get("grade")) if obj.get("grade") is not None else "未知",
            "has_images": bool(obj.get("has_images", obj.get("has_input_images", False))),
            "difficulty": obj.get("difficulty") or "未知",
        }
    return mapping


def grade_one(pred_rec: dict[str, Any] | None, gold: dict[str, Any]) -> dict[str, Any]:
    qtype = gold["question_type"]
    gold_ans = gold["answers"]
    status = pred_rec.get("status", "missing") if pred_rec else "missing"
    pred_ans = pred_rec.get("answer") if pred_rec else None
    parsed = status == "ok" and pred_ans is not None

    correct = False
    em_strict = 0.0
    em_norm = 0.0
    bleu1 = 0.0
    error_tag = "ok"

    if not parsed:
        error_tag = status
    elif qtype == "single_choice":
        gold_letter = gold_ans[0].upper() if gold_ans else ""
        pred_letter = str(pred_ans).strip().upper()
        correct = pred_letter == gold_letter
        em_strict = em_norm = bleu1 = 1.0 if correct else 0.0
        error_tag = "correct" if correct else "wrong_choice"
    elif qtype == "multiple_choice":
        gold_set = set(a.upper() for a in gold_ans)
        if isinstance(pred_ans, list):
            pred_set = set(str(a).upper() for a in pred_ans)
        else:
            pred_set = set(re.findall(r"[A-Z]", str(pred_ans).upper()))
        correct = pred_set == gold_set
        em_strict = em_norm = bleu1 = 1.0 if correct else 0.0
        if correct:
            error_tag = "correct"
        elif pred_set < gold_set:
            error_tag = "mc_omission"
        elif pred_set > gold_set:
            error_tag = "mc_over_selection"
        else:
            error_tag = "mc_wrong_set"
    else:
        pred_str = str(pred_ans).strip()
        em_strict = 1.0 if any(pred_str == g.strip() for g in gold_ans) else 0.0
        norm_pred = normalize_text_answer(pred_str)
        norm_golds = [normalize_text_answer(g) for g in gold_ans]
        em_norm = 1.0 if (norm_pred and norm_pred in norm_golds) else 0.0
        bleu1 = compute_bleu1(pred_str, gold_ans)
        correct = em_norm == 1.0
        error_tag = "correct" if correct else ("partial_overlap" if bleu1 >= 0.5 else "wrong_text")

    return {
        "id": gold["id"],
        "group": gold["group"],
        "question_type": qtype,
        "subject": gold["subject"],
        "grade": gold["grade"],
        "modality": "带图" if gold["has_images"] else "纯文字",
        "difficulty": gold["difficulty"],
        "status": status,
        "parsed": parsed,
        "pred_answer": pred_ans,
        "gold_answers": gold_ans,
        "correct": correct,
        "em_strict": em_strict,
        "em_norm": em_norm,
        "bleu1": bleu1,
        "error_tag": error_tag,
        "latency_seconds": float(pred_rec.get("latency_seconds", 0.0)) if pred_rec else 0.0,
    }


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    parsed = sum(1 for r in rows if r["parsed"])
    correct = sum(1 for r in rows if r["correct"])
    em_strict_sum = sum(r["em_strict"] for r in rows)
    em_norm_sum = sum(r["em_norm"] for r in rows)
    bleu1_sum = sum(r["bleu1"] for r in rows)
    err_counts = Counter(r["error_tag"] for r in rows)
    return {
        "total": total,
        "parsed": parsed,
        "correct": correct,
        "parse_rate": round(parsed / total, 6) if total else 0.0,
        "accuracy": round(correct / total, 6) if total else 0.0,
        "accuracy_among_parsed": round(correct / parsed, 6) if parsed else 0.0,
        "em_strict": round(em_strict_sum / total, 6) if total else 0.0,
        "em_norm": round(em_norm_sum / total, 6) if total else 0.0,
        "bleu1": round(bleu1_sum / total, 6) if total else 0.0,
        "error_tags": dict(err_counts.most_common()),
    }


def score_predictions(
    predictions_file: Path,
    answers_file: Path,
    out_dir: Path,
    *,
    spot_check_n: int = 30,
    seed: int = 20261207,
) -> dict[str, Any]:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    answers_map = load_answers_map(answers_file)
    preds_map: dict[str, dict[str, Any]] = {}
    model_name = "unknown"
    for ln in predictions_file.read_text(encoding="utf-8-sig").splitlines():
        s = ln.strip()
        if not s:
            continue
        obj = json.loads(s)
        preds_map[obj["id"]] = obj
        if obj.get("model"):
            model_name = str(obj["model"])

    # Score against all gold items that appear in predictions (or full gold set if matched)
    target_ids = [iid for iid in answers_map if iid in preds_map]
    if len(target_ids) < len(answers_map):
        # Record coverage explicitly; still evaluate over full gold set if >= 90%, else matched subset
        coverage_ids = list(answers_map.keys()) if len(preds_map) >= 0.9 * len(answers_map) else target_ids
    else:
        coverage_ids = list(answers_map.keys())

    outcomes = [grade_one(preds_map.get(iid), answers_map[iid]) for iid in coverage_ids]
    overall = aggregate(outcomes)

    dims = ["question_type", "modality", "subject", "grade", "group", "difficulty"]
    by_dim: dict[str, dict[str, Any]] = {}
    csv_rows: list[dict[str, Any]] = []
    for dim in dims:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for o in outcomes:
            buckets[str(o[dim])].append(o)
        by_dim[dim] = {}
        for grp, grp_rows in sorted(buckets.items()):
            agg = aggregate(grp_rows)
            by_dim[dim][grp] = agg
            csv_rows.append({
                "model": model_name,
                "dimension": dim,
                "group": grp,
                "total": agg["total"],
                "parsed": agg["parsed"],
                "correct": agg["correct"],
                "parse_rate": agg["parse_rate"],
                "accuracy": agg["accuracy"],
                "accuracy_among_parsed": agg["accuracy_among_parsed"],
                "em_strict": agg["em_strict"],
                "em_norm": agg["em_norm"],
                "bleu1": agg["bleu1"],
            })

    score_report = {
        "schema": "edumathbench-class-score-v1",
        "scored_at": utc_now(),
        "model": model_name,
        "predictions_file": str(predictions_file),
        "answers_file": str(answers_file),
        "gold_total": len(answers_map),
        "matched_predictions": len(target_ids),
        "overall": overall,
        "by_dimension": by_dim,
    }
    (out_dir / "score.json").write_text(json.dumps(score_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "item_outcomes.jsonl").write_text(
        "\n".join(json.dumps(o, ensure_ascii=False) for o in outcomes) + ("\n" if outcomes else ""),
        encoding="utf-8",
    )

    with (out_dir / "by_dimension.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "model", "dimension", "group", "total", "parsed", "correct",
                "parse_rate", "accuracy", "accuracy_among_parsed", "em_strict", "em_norm", "bleu1",
            ],
        )
        writer.writeheader()
        writer.writerows(csv_rows)

    # Generate stratified spot-check CSV prioritizing parse failures & wrong answers for human review
    rng = random.Random(seed)
    failures = [o for o in outcomes if not o["parsed"]]
    wrongs = [o for o in outcomes if o["parsed"] and not o["correct"]]
    corrects = [o for o in outcomes if o["correct"]]
    rng.shuffle(failures)
    rng.shuffle(wrongs)
    rng.shuffle(corrects)
    sample = failures[: max(5, spot_check_n // 3)] + wrongs[: max(10, spot_check_n // 2)]
    rem = max(0, spot_check_n - len(sample))
    sample += corrects[:rem]

    with (out_dir / "spot_check_sample.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "id", "question_type", "subject", "modality", "status", "error_tag",
                "pred_answer", "gold_answers", "human_error_category", "human_note",
            ],
        )
        writer.writeheader()
        for o in sample:
            writer.writerow({
                "id": o["id"],
                "question_type": o["question_type"],
                "subject": o["subject"],
                "modality": o["modality"],
                "status": o["status"],
                "error_tag": o["error_tag"],
                "pred_answer": json.dumps(o["pred_answer"], ensure_ascii=False),
                "gold_answers": json.dumps(o["gold_answers"], ensure_ascii=False),
                "human_error_category": "",
                "human_note": "",
            })
    return score_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline multi-metric scorer for class evaluation runs.")
    parser.add_argument("--predictions", required=True, help="Path to predictions.jsonl.")
    parser.add_argument("--answers", required=True, help="Path to offline answers JSONL.")
    parser.add_argument("--out-dir", required=True, help="Output directory for score.json, by_dimension.csv, item_outcomes.jsonl.")
    parser.add_argument("--spot-check", type=int, default=30, help="Number of items to sample for human spot-check CSV.")
    args = parser.parse_args()

    rep = score_predictions(Path(args.predictions), Path(args.answers), Path(args.out_dir), spot_check_n=args.spot_check)
    print(json.dumps({
        "model": rep["model"],
        "overall": rep["overall"],
        "by_question_type": {k: v["accuracy"] for k, v in rep["by_dimension"].get("question_type", {}).items()},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
