#!/usr/bin/env python3
"""Module 02: subject-stratified and stage-delta analysis (V2.1).

Reads a paired single-choice comparison table and writes one row per
original subject x stage combination with the shared-valid denominator and
the 9B-minus-7B accuracy delta.  Python 3.10+, standard library only.
"""
from __future__ import annotations

import csv
import json
import sys
from fractions import Fraction
from pathlib import Path

HEADER = [
    "模型", "学科", "学段", "两模型共同有效数",
    "共同答对", "仅9B正确", "仅7B正确", "共同答错",
]
OUTPUT_HEADER = ["subject", "stage", "n", "delta"]
STAGE_LOW = "初中"
STAGE_HIGH = "高中"
STAGE_ORDER = (STAGE_LOW, STAGE_HIGH)


class InputError(ValueError):
    """Raised when the input table violates the module 02 contract."""


def _non_negative_int(value: str, row_no: int, field: str) -> int:
    text = value.strip()
    if text == "":
        raise InputError(f"第 {row_no} 行 {field} 为空")
    if text.startswith("+"):
        text = text[1:]
    try:
        number = int(text, 10)
    except ValueError as exc:
        raise InputError(f"第 {row_no} 行 {field} 不是整数: {value!r}") from exc
    if number < 0:
        raise InputError(f"第 {row_no} 行 {field} 不能为负数: {number}")
    return number


def _forbid_float(text: str) -> None:
    # int(text, 10) already rejects floats such as "1.0", but guard clear error text.
    if any(ch in text for ch in ".eE"):
        raise InputError(f"计数字段必须为整数: {text!r}")
    return None


def _delta_text(delta: float | None) -> str:
    if delta is None:
        return "null"
    if delta == 0:
        return "0"
    text = f"{delta:.10f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def parse_rows(rows: list[list[str]]) -> list[tuple[str, str, int, str]]:
    """Validate parsed CSV rows (header included) and return output rows."""
    if not rows:
        raise InputError("输入文件为空，缺少表头")
    if len(set(rows[0])) != len(rows[0]) or rows[0] != HEADER:
        raise InputError("表头必须严格为: " + ",".join(HEADER))
    if len(rows) < 2:
        raise InputError("输入至少需要一行数据")
    seen: set[tuple[str, str]] = set()
    result: list[tuple[str, str, int, str]] = []
    width = len(HEADER)
    for index, row in enumerate(rows[1:], start=2):
        if len(row) != width:
            raise InputError(f"第 {index} 行有 {len(row)} 列，应为 {width} 列")
        model, subject, stage = row[0], row[1], row[2]
        if not model.strip() or not subject.strip() or not stage.strip():
            raise InputError(f"第 {index} 行模型/学科/学段不能为空")
        values = []
        for field, raw in zip(HEADER[3:], row[3:]):
            _forbid_float(raw)
            values.append(_non_negative_int(raw, index, field))
        n, both_right, only9, only7, both_wrong = values
        if both_right + only9 + only7 + both_wrong != n:
            raise InputError(
                f"第 {index} 行四格之和 {both_right + only9 + only7 + both_wrong} "
                f"不等于共同有效数 {n}"
            )
        if both_right + only9 > n or both_right + only7 > n:
            raise InputError(f"第 {index} 行单独模型正确数超过共同有效数")
        key = (subject, stage)
        if key in seen:
            raise InputError(f"第 {index} 行学科与学段组合重复: {subject}/{stage}")
        seen.add(key)
        delta = None if n == 0 else (only9 - only7) / n
        result.append((subject, stage, n, _delta_text(delta)))
    return result


def analyze(input_path: str | Path, output_path: str | Path) -> list[tuple[str, str, int, str]]:
    """Read UTF-8 (optional BOM) input CSV and write LF-terminated output CSV."""
    input_path = Path(input_path)
    try:
        with input_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError as exc:
        raise InputError(f"无法读取输入文件 {input_path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"输入文件不是有效的 UTF-8: {exc}") from exc
    result = parse_rows(rows)
    output_path = Path(output_path)
    if output_path.resolve() == input_path.resolve():
        raise InputError("输出路径不能与输入路径相同")
    try:
        with output_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(OUTPUT_HEADER)
            writer.writerows(result)
    except OSError as exc:
        raise InputError(f"无法写入输出文件 {output_path}: {exc}") from exc
    return result


def _number(value: Fraction | None) -> float | None:
    if value is None:
        return None
    result = round(float(value), 10)
    return 0.0 if result == 0 else result


def _summary_core(items: list[tuple[str, str, int, Fraction | None]]) -> dict:
    """Compute stage summaries, same-subject contrasts and missing combinations."""
    stages_present = sorted({stage for _, stage, _, _ in items})
    stage_weighted: dict[str, dict] = {}
    weighted_num: dict[str, Fraction] = {}
    weighted_den: dict[str, int] = {}
    for stage in stages_present:
        stage_items = [item for item in items if item[1] == stage]
        total_n = sum(n for _, _, n, _ in stage_items)
        num = Fraction(0)
        denom_n = 0
        for _, _, n, delta in stage_items:
            if delta is not None and n > 0:
                num += n * delta
                denom_n += n
        stage_weighted[stage] = {
            "n": total_n,
            "delta": _number(num / denom_n if denom_n else None),
        }
        weighted_num[stage] = num
        weighted_den[stage] = denom_n

    def weighted_delta(stage: str) -> Fraction | None:
        if weighted_den.get(stage, 0) == 0:
            return None
        return weighted_num[stage] / weighted_den[stage]

    low_delta = weighted_delta(STAGE_LOW)
    high_delta = weighted_delta(STAGE_HIGH)
    weighted_diff = (
        high_delta - low_delta
        if low_delta is not None and high_delta is not None
        else None
    )

    pivot: dict[str, dict[str, tuple[int, Fraction | None]]] = {}
    for subject, stage, n, delta in items:
        pivot.setdefault(subject, {})[stage] = (n, delta)

    common: list[tuple[str, int, int, Fraction, Fraction]] = []
    for subject in sorted(pivot):
        low = pivot[subject].get(STAGE_LOW)
        high = pivot[subject].get(STAGE_HIGH)
        if (
            low is not None
            and high is not None
            and low[1] is not None
            and high[1] is not None
            and low[0] > 0
            and high[0] > 0
        ):
            common.append((subject, low[0], high[0], low[1], high[1]))

    equal_diff = None
    weighted_same_diff = None
    if common:
        equal_diff = sum((high - low for _, _, _, low, high in common), Fraction(0)) / len(common)
        low_num = sum((n * low for _, n, _, low, _ in common), Fraction(0))
        high_num = sum((n * high for _, _, n, _, high in common), Fraction(0))
        low_n = sum(n for _, n, _, _, _ in common)
        high_n = sum(n for _, _, n, _, _ in common)
        weighted_same_diff = high_num / high_n - low_num / low_n

    opposite = [
        subject
        for subject, _, _, low, high in common
        if high < low
    ]
    max_change = None
    if not opposite and common:
        subject, _, _, low, high = max(common, key=lambda row: abs(row[4] - row[3]))
        max_change = {"subject": subject, "change": _number(high - low)}

    all_subjects = sorted(pivot)
    missing = [
        [subject, stage]
        for subject in all_subjects
        for stage in STAGE_ORDER
        if stage not in pivot[subject]
    ]

    return {
        "stage_weighted": stage_weighted,
        "weighted_stage_diff": _number(weighted_diff),
        "equal_weight_same_subject_diff": _number(equal_diff),
        "weighted_same_subject_diff": _number(weighted_same_diff),
        "opposite_direction_subjects": opposite,
        "max_change_subject": max_change,
        "missing_stage_combinations": missing,
    }


def summarize(
    rows: list[tuple[str, str, int, str]],
    threshold: int = 300,
) -> dict:
    """Extension summaries over analyze() output rows.

    The output CSV stays one row per subject x stage. This function reports
    weighted and equal-weight stage contrasts, direction checks, missing
    combinations and a minimum-sample sensitivity summary (default n >= 300).
    """
    items: list[tuple[str, str, int, Fraction | None]] = []
    for subject, stage, n, delta_text in rows:
        delta = None if delta_text == "null" else Fraction(delta_text)
        items.append((subject, stage, int(n), delta))
    result = _summary_core(items)
    kept = [item for item in items if item[2] >= threshold]
    result["threshold"] = threshold
    result["threshold_kept_rows"] = len(kept)
    result["thresholded"] = _summary_core(kept)
    return result


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    show_summary = False
    if "--summary" in args:
        if args[-1] != "--summary" or args.count("--summary") != 1:
            print("用法: python analyze.py 输入.csv 输出.csv [--summary]", file=sys.stderr)
            return 2
        show_summary = True
        args = args[:-1]
    if len(args) != 2:
        print("用法: python analyze.py 输入.csv 输出.csv [--summary]", file=sys.stderr)
        return 2
    try:
        rows = analyze(args[0], args[1])
    except InputError as exc:
        print(f"输入错误: {exc}", file=sys.stderr)
        return 1
    if show_summary:
        print(json.dumps(summarize(rows), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
