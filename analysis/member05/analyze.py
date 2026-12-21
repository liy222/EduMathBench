"""模块 05 · 规模回退与效率。

输入按"较小规模→较大规模"组合、每题型一行给出配对计数，
输出每个相邻规模组合一行：净提升、回退数、全轮秒差。
只依赖标准库，导入本模块不会执行主程序。
"""
import csv
import math
import sys

TYPES = ("single_choice", "multiple_choice", "fill_blank")

REQUIRED = (
    "较小规模B", "较大规模B", "题型", "五档共同有效", "两档都对",
    "从错到对", "从对到错", "两档都错", "小模型精度", "大模型精度",
    "小模型全轮秒数", "大模型全轮秒数",
)

OUT_COLUMNS = (
    "small", "large", "net_macro", "regressions", "seconds_delta",
    "transition_total", "wrong_to_right", "right_to_wrong",
    "regression_rate", "warning", "precision",
)

# 回退数占小模型已答对题数的比例，用于标注需要复核的跃迁。
WARN_RATE = 0.05
SEVERE_RATE = 0.10


class InputError(ValueError):
    """输入不满足接口约定。"""


def read_table(path):
    """读入并校验表头、列数与四格和，返回数据行。"""
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
    except OSError as exc:
        raise InputError(f"读不到输入文件：{exc}") from exc
    if not rows:
        raise InputError("输入文件为空")
    if tuple(rows[0]) != REQUIRED:
        raise InputError("表头与接口规范不一致")
    body = []
    for line_no, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(REQUIRED):
            raise InputError(f"第 {line_no} 行有 {len(row)} 列，应为 {len(REQUIRED)} 列")
        body.append((line_no, row))
    if not body:
        raise InputError("没有数据行")
    return body


def _count(text, line_no, name):
    try:
        value = int(text.strip())
    except ValueError as exc:
        raise InputError(f"第 {line_no} 行 {name} 不是整数：{text!r}") from exc
    if value < 0:
        raise InputError(f"第 {line_no} 行 {name} 为负数")
    return value


def _seconds(text, line_no, name):
    text = text.strip()
    if text == "" or text.lower() == "null":
        return None
    try:
        value = float(text)
    except ValueError as exc:
        raise InputError(f"第 {line_no} 行 {name} 不是数值：{text!r}") from exc
    if not math.isfinite(value):
        raise InputError(f"第 {line_no} 行 {name} 不是有限数：{text!r}")
    if value < 0:
        raise InputError(f"第 {line_no} 行 {name} 为负数：{text!r}")
    return value


def group_pairs(body):
    """按 (小, 大) 归组，保持首次出现顺序。"""
    order = []
    blocks = {}
    for line_no, row in body:
        key = (row[0].strip(), row[1].strip())
        block = blocks.get(key)
        if block is None:
            block = {"types": {}, "small_precision": None, "large_precision": None,
                     "small_seconds": None, "large_seconds": None,
                     "seconds_set": False, "line": line_no}
            blocks[key] = block
            order.append(key)
        kind = row[2].strip()
        if kind not in TYPES:
            raise InputError(f"第 {line_no} 行题型不在约定内：{kind!r}")
        if kind in block["types"]:
            raise InputError(f"第 {line_no} 行：{key[0]}→{key[1]} 的 {kind} 重复出现")
        n = _count(row[3], line_no, "五档共同有效")
        both = _count(row[4], line_no, "两档都对")
        gained = _count(row[5], line_no, "从错到对")
        lost = _count(row[6], line_no, "从对到错")
        missed = _count(row[7], line_no, "两档都错")
        if both + gained + lost + missed != n:
            raise InputError(f"第 {line_no} 行四格之和 {both + gained + lost + missed} 与分母 {n} 不符")
        block["types"][kind] = {"n": n, "both": both, "gained": gained, "lost": lost}
        # 精度标签整组共用一份，出现分歧就报错，不再让后一行覆盖前一行。
        small_p = row[8].strip()
        large_p = row[9].strip()
        if block["small_precision"] is None:
            block["small_precision"], block["large_precision"] = small_p, large_p
        elif (small_p, large_p) != (block["small_precision"], block["large_precision"]):
            raise InputError(f"第 {line_no} 行：同一组合的模型精度标签不一致")
        # 时间在同一组合的各行重复，只记一次，并核对是否真的重复。
        small_s = _seconds(row[10], line_no, "小模型全轮秒数")
        large_s = _seconds(row[11], line_no, "大模型全轮秒数")
        if not block["seconds_set"]:
            block["small_seconds"] = small_s
            block["large_seconds"] = large_s
            block["seconds_set"] = True
        elif (small_s, large_s) != (block["small_seconds"], block["large_seconds"]):
            raise InputError(f"第 {line_no} 行：同一组合的全轮秒数不一致")
    return order, blocks


def _ratio(numerator, denominator):
    return None if denominator == 0 else numerator / denominator


def build_record(key, block):
    """一个相邻跃迁的整行结果。"""
    total_n = both = gained = lost = 0
    scores = []
    for kind in TYPES:
        item = block["types"].get(kind)
        if item is None:
            continue
        total_n += item["n"]
        both += item["both"]
        gained += item["gained"]
        lost += item["lost"]
        if item["n"] > 0:
            scores.append((item["gained"] - item["lost"]) / item["n"])
    # 三个题型各有有效分母才给宏平均，缺一类就留 null，避免用两档冒充三档口径。
    net_macro = sum(scores) / len(TYPES) if len(scores) == len(TYPES) else None
    small_correct = both + lost
    rate = _ratio(lost, small_correct)
    if rate is None:
        warning = "na"
    elif rate >= SEVERE_RATE:
        warning = "severe"
    elif rate >= WARN_RATE:
        warning = "warn"
    else:
        warning = "ok"
    small_s, large_s = block["small_seconds"], block["large_seconds"]
    seconds_delta = None if small_s is None or large_s is None else large_s - small_s
    return {
        "small": key[0],
        "large": key[1],
        "net_macro": net_macro,
        "regressions": lost,
        "seconds_delta": seconds_delta,
        "transition_total": total_n,
        "wrong_to_right": gained,
        "right_to_wrong": lost,
        "regression_rate": rate,
        "warning": warning,
        "precision": f"{block['small_precision']}->{block['large_precision']}",
    }


def boundary_conflicts(order, blocks):
    """相邻两次比较里，中间档的正确数应当一致。"""
    problems = []
    for first, second in zip(order, order[1:]):
        if first[1] != second[0]:
            problems.append((first[1], second[0], "相邻组合的规模标签接不上"))
            continue
        left = blocks[first]["types"]
        right = blocks[second]["types"]
        for kind in TYPES:
            if kind not in left or kind not in right:
                continue
            as_large = left[kind]["both"] + left[kind]["gained"]
            as_small = right[kind]["both"] + right[kind]["lost"]
            if as_large != as_small:
                problems.append((first[1], kind, as_large, as_small))
    return problems


NUMERIC = (
    "net_macro", "regressions", "seconds_delta", "transition_total",
    "wrong_to_right", "right_to_wrong", "regression_rate",
)


def format_number(value):
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    text = f"{value:.10f}".rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def write_table(path, records):
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(OUT_COLUMNS)
            for record in records:
                writer.writerow([
                    format_number(record[name]) if name in NUMERIC else record[name]
                    for name in OUT_COLUMNS
                ])
    except OSError as exc:
        raise InputError(f"写不出结果文件：{exc}") from exc


def analyze(source, target):
    """读输入、写输出，同时返回记录与中间档冲突。"""
    body = read_table(source)
    order, blocks = group_pairs(body)
    records = [build_record(key, blocks[key]) for key in order]
    write_table(target, records)
    return records, boundary_conflicts(order, blocks)


def main(argv):
    if len(argv) != 2:
        print("用法：python analyze.py 输入.csv 输出.csv", file=sys.stderr)
        return 2
    try:
        records, problems = analyze(argv[0], argv[1])
    except InputError as exc:
        print(f"输入有问题：{exc}", file=sys.stderr)
        return 1
    for record in records:
        print(
            f"{record['small']}→{record['large']}  "
            f"net_macro={format_number(record['net_macro'])}  "
            f"regressions={record['regressions']}  "
            f"seconds_delta={format_number(record['seconds_delta'])}  "
            f"{record['warning']}"
        )
    for problem in problems:
        print(f"中间档冲突：{problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
