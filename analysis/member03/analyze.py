#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模块 03「多选诊断与 F1」接口 v2 实现（仅 Python 标准库，Python 3.10+）。

用法：
    python analyze.py 输入.csv 输出.csv

输入表头（严格顺序，UTF-8，兼容 BOM）：
    模型,共同有效数,全对,仅漏选,仅多选,漏选且多选,TP,FP,FN

输出必需前缀（严格顺序）：
    model,exact,micro_f1
末尾允许追加指标列；本实现追加多选错误诊断列（均为小数或小写 null）。

口径：
- exact 按题计算：全对 / 共同有效数。
- micro_f1 按选项计算：2TP / (2TP + FP + FN)，分母为 0 时输出 null。
- 三类互斥错误（仅漏选 / 仅多选 / 漏选且多选）按题互斥，合计等于“共同有效数 - 全对”；
  混合错误在“总错误题数”中只计一次，但在“包含漏选 / 包含多选”两套口径中各计一次，
  因此两个包含比例之和可以大于 1，这是设计使然，不是重复计入总错误。
- 混合错误敏感性：基线按 50/50 分摊到遗漏与多选；扩展另取 2/3 偏向遗漏的固定分摊做压力测试。
  固定比例只是敏感性假设，不能从计数推断模型的思维过程。

导入本模块不会运行主程序。非法输入以非零退出码结束并向 stderr 说明原因。
输出 CSV 固定 LF 行尾、UTF-8 无 BOM，不含时间戳与本地路径。
"""

import csv
import sys
from pathlib import Path

# ---- 接口常量 -------------------------------------------------------------

REQUIRED_HEADER = [
    "模型", "共同有效数", "全对", "仅漏选", "仅多选", "漏选且多选", "TP", "FP", "FN",
]

# 输出表头：前三项为接口 v2 必需前缀，其余为模块诊断/扩展指标。
OUTPUT_HEADER = [
    "model", "exact", "micro_f1",
    "wrong_rate",
    "miss_only_share", "extra_only_share", "mixed_share",
    "miss_inclusive_share", "extra_inclusive_share",
    "miss_split_half", "extra_split_half",
    "miss_split_alt23", "extra_split_alt23",
]

# 扩展任务选定的替代分摊比例：混合错误中 2/3 计入遗漏、1/3 计入多选。
# 取值理由：基线 50/50 是无先验的中性分摊；2/3 偏向遗漏用于压力测试“结论是否依赖
# 对混合错误的归属假设”。本模块没有逐题/逐选项的混合归因数据，固定比例仅用于敏感性分析，
# 不代表实测的遗漏/多选构成。
ALT_OMISSION_WEIGHT = 2.0 / 3.0

# 计数列（除模型名外的全部输入列）。
_COUNT_COLUMNS = REQUIRED_HEADER[1:]


class InputError(Exception):
    """输入文件结构或数值不合法。"""


# ---- 解析与校验 -----------------------------------------------------------

def _parse_nonneg_int(value, column, model):
    text = value.strip()
    if text == "":
        raise InputError(f"模型 {model!r} 的列 {column!r} 为空，需要非负整数")
    try:
        number = int(text)
    except ValueError as exc:
        raise InputError(f"模型 {model!r} 的列 {column!r}={value!r} 不是整数") from exc
    if number < 0:
        raise InputError(f"模型 {model!r} 的列 {column!r} 为负数：{number}")
    return number


def parse_input(path):
    """读取并校验输入 CSV，返回 list[dict]（保持输入行序，键为原始中文表头）。"""
    p = Path(path)
    try:
        with p.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except FileNotFoundError as exc:
        raise InputError(f"输入文件不存在：{p}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"输入文件不是合法 UTF-8 文本：{p}（{exc}）") from exc
    except OSError as exc:
        raise InputError(f"无法读取输入文件：{p}（{exc}）") from exc

    if not rows:
        raise InputError("输入文件为空，缺少表头")
    header = rows[0]
    if header != REQUIRED_HEADER:
        raise InputError(
            "输入表头不符。\n期望：" + ",".join(REQUIRED_HEADER)
            + "\n实际：" + ",".join(header)
        )
    if len(rows) < 2:
        raise InputError("输入文件只有表头，没有数据行")

    records = []
    seen_models = set()
    for line_no, row in enumerate(rows[1:], start=2):
        if len(row) != len(REQUIRED_HEADER):
            raise InputError(
                f"第 {line_no} 行字段数为 {len(row)}，应为 {len(REQUIRED_HEADER)}"
            )
        model = row[0]
        if model.strip() == "":
            raise InputError(f"第 {line_no} 行模型名为空")
        if model in seen_models:
            raise InputError(f"模型 {model!r} 重复出现，一个键只能有一行")
        seen_models.add(model)

        record = {"模型": model}
        for col, raw in zip(_COUNT_COLUMNS, row[1:]):
            record[col] = _parse_nonneg_int(raw, col, model)

        n = record["共同有效数"]
        full = record["全对"]
        miss_only = record["仅漏选"]
        extra_only = record["仅多选"]
        mixed = record["漏选且多选"]

        # 研究复查重点：三类互斥错误 + 全对 必须恰好覆盖全部共同有效题。
        if full + miss_only + extra_only + mixed != n:
            raise InputError(
                f"模型 {model!r} 分区恒等式不成立：全对 {full} + 仅漏选 {miss_only} "
                f"+ 仅多选 {extra_only} + 漏选且多选 {mixed} = "
                f"{full + miss_only + extra_only + mixed}，不等于共同有效数 {n}"
            )
        records.append(record)

    return records


# ---- 指标计算 -------------------------------------------------------------

def _ratio(numerator, denominator):
    """分母为 0 时返回 None（输出 null），否则返回小数比率。"""
    if denominator == 0:
        return None
    return numerator / denominator


def compute_model(record):
    """对单个模型记录计算全部输出指标，返回 dict（值为 float 或 None）。

    预期值全部由输入计数独立推导；本函数不读取任何外部数据。
    """
    n = record["共同有效数"]
    full = record["全对"]
    miss_only = record["仅漏选"]
    extra_only = record["仅多选"]
    mixed = record["漏选且多选"]
    tp = record["TP"]
    fp = record["FP"]
    fn = record["FN"]

    exact = _ratio(full, n)

    f1_denom = 2 * tp + fp + fn
    micro_f1 = _ratio(2 * tp, f1_denom)

    # 有效答错按题计：三类互斥错误之和；混合错误在此只计一次。
    wrong = miss_only + extra_only + mixed
    wrong_rate = _ratio(wrong, n)

    # 第一套：互斥错误占全部有效答错的比例（三者之和为 1，零错误时为 null）。
    miss_only_share = _ratio(miss_only, wrong)
    extra_only_share = _ratio(extra_only, wrong)
    mixed_share = _ratio(mixed, wrong)

    # 第二套：包含混合错误的比例（混合错误同时计入两侧，二者之和可以大于 1）。
    miss_inclusive_share = _ratio(miss_only + mixed, wrong)
    extra_inclusive_share = _ratio(extra_only + mixed, wrong)

    # 敏感性基线：混合错误各分一半。
    miss_split_half = _ratio(miss_only + 0.5 * mixed, wrong)
    extra_split_half = _ratio(extra_only + 0.5 * mixed, wrong)

    # 扩展：替代分摊比例（2/3 偏向遗漏），与 50/50 基线比较。
    miss_split_alt23 = _ratio(miss_only + ALT_OMISSION_WEIGHT * mixed, wrong)
    extra_split_alt23 = _ratio(
        extra_only + (1.0 - ALT_OMISSION_WEIGHT) * mixed, wrong
    )

    return {
        "model": record["模型"],
        "exact": exact,
        "micro_f1": micro_f1,
        "wrong_rate": wrong_rate,
        "miss_only_share": miss_only_share,
        "extra_only_share": extra_only_share,
        "mixed_share": mixed_share,
        "miss_inclusive_share": miss_inclusive_share,
        "extra_inclusive_share": extra_inclusive_share,
        "miss_split_half": miss_split_half,
        "extra_split_half": extra_split_half,
        "miss_split_alt23": miss_split_alt23,
        "extra_split_alt23": extra_split_alt23,
    }


def format_value(value):
    """模型名原样输出；比率统一格式化为六位小数；None 输出小写 null。"""
    if isinstance(value, str):
        return value
    if value is None:
        return "null"
    return f"{value:.6f}"


def write_output(path, results):
    """以固定 LF 行尾、UTF-8 无 BOM 写出结果 CSV。"""
    out_path = Path(path)
    try:
        with out_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(OUTPUT_HEADER)
            for item in results:
                writer.writerow([format_value(item[col]) for col in OUTPUT_HEADER])
    except OSError as exc:
        raise InputError(f"无法写入输出文件：{out_path}（{exc}）") from exc


def analyze_file(input_path, output_path):
    """完整流程：解析 -> 计算 -> 写出，返回结果列表（供测试复用）。"""
    records = parse_input(input_path)
    results = [compute_model(record) for record in records]
    write_output(output_path, results)
    return results


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("用法：python analyze.py 输入.csv 输出.csv\n")
        return 2
    try:
        analyze_file(argv[0], argv[1])
    except InputError as exc:
        sys.stderr.write(f"错误：{exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
