#!/usr/bin/env python3
"""Module 02: subject-stratified and stage-delta analysis (V2.1).

Reads a paired single-choice comparison table and writes one row per
original subject x stage combination with the shared-valid denominator and
the 9B-minus-7B accuracy delta.  Python 3.10+, standard library only.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

HEADER = [
    "模型", "学科", "学段", "两模型共同有效数",
    "共同答对", "仅9B正确", "仅7B正确", "共同答错",
]
OUTPUT_HEADER = ["subject", "stage", "n", "delta"]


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


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("用法: python analyze.py 输入.csv 输出.csv", file=sys.stderr)
        return 2
    try:
        analyze(args[0], args[1])
    except InputError as exc:
        print(f"输入错误: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
