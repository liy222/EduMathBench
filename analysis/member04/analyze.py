"""模块 04：填空规范化与覆盖分析。

用法：python analyze.py 输入.csv 输出.csv

仅使用 Python 标准库（3.10+）。输入列固定为：
模型,应测,有效正确,有效答错,漏答,未尝试,请求失败,无法解析,格式错误,严格匹配正确
输出必需前缀为 model,coverage,normalized,strict,lower,upper，其后追加扩展列。
"""
from __future__ import annotations

import csv
import re
import sys
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path

INPUT_HEADER = [
    '模型', '应测', '有效正确', '有效答错',
    '漏答', '未尝试', '请求失败', '无法解析', '格式错误', '严格匹配正确',
]
ANOMALY_FIELDS = ['漏答', '未尝试', '请求失败', '无法解析', '格式错误']
OUTPUT_HEADER = [
    'model', 'coverage', 'normalized', 'strict', 'lower', 'upper',
    'anomaly_rate', 'gap', 'scenario_50', 'top_anomaly_share',
    'loss_incorrect_share', 'loss_anomaly_share', 'interval_width',
]
# 扩展：情景估算采用的异常恢复比例（0.5 表示区间 [lower, upper] 的中点）。
RECOVERY_RATE = Fraction(1, 2)
DIGITS = 6
_QUANT = Decimal(1).scaleb(-DIGITS)


class InputError(ValueError):
    """输入文件不满足接口约定。"""


def _fmt(value: Fraction | None) -> str:
    """把 [0,1] 内的分数格式化为 6 位小数；None 输出小写 null。"""
    if value is None:
        return 'null'
    if value < 0 or value > 1:
        raise AssertionError(f'比率超出 [0, 1]：{value}')
    dec = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(
        _QUANT, rounding=ROUND_HALF_UP
    )
    return format(dec, 'f')


def _ratio(numerator: int, denominator: int) -> Fraction | None:
    """零分母返回 None。"""
    if denominator == 0:
        return None
    return Fraction(numerator, denominator)


def _parse_count(text: str, row_no: int, field: str) -> int:
    s = text.strip()
    if not re.fullmatch(r'[0-9]+', s):
        raise InputError(f'第 {row_no} 行「{field}」必须是非负整数，实际为 {text!r}')
    return int(s)


def analyze_table(rows: list[list[str]]) -> list[list[str]]:
    """校验整张输入表并返回输出表的全部数据行（不含表头）。"""
    if not rows:
        raise InputError('输入文件为空，缺少表头')
    header = rows[0]
    if header != INPUT_HEADER:
        raise InputError(
            '表头不符合接口约定。期望：' + ','.join(INPUT_HEADER) +
            '；实际：' + ','.join(header)
        )
    results: list[list[str]] = []
    seen: set[str] = set()
    for idx, row in enumerate(rows[1:], start=2):
        if len(row) == 0:
            continue  # 跳过真正的空行
        if len(row) != len(INPUT_HEADER):
            raise InputError(
                f'第 {idx} 行有 {len(row)} 列，期望 {len(INPUT_HEADER)} 列'
            )
        model = row[0]
        if model.strip() == '':
            raise InputError(f'第 {idx} 行模型名为空')
        if model in seen:
            raise InputError(f'第 {idx} 行模型名重复：{model}')
        seen.add(model)

        counts = [
            _parse_count(row[j], idx, INPUT_HEADER[j])
            for j in range(1, len(INPUT_HEADER))
        ]
        expected, correct, wrong = counts[0], counts[1], counts[2]
        anomalies = counts[3:8]
        strict_correct = counts[8]

        anomaly_total = sum(anomalies)
        reconciled = correct + wrong + anomaly_total
        if reconciled != expected:
            raise InputError(
                f'第 {idx} 行「{model}」计数不平衡：'
                f'有效正确+有效答错+五类异常={reconciled}，应测={expected}'
            )
        if strict_correct > correct:
            raise InputError(
                f'第 {idx} 行「{model}」严格匹配正确（{strict_correct}）'
                f'大于有效正确（{correct}）'
            )

        valid = correct + wrong
        coverage = _ratio(valid, expected)
        normalized = _ratio(correct, valid)
        strict = _ratio(strict_correct, valid)
        lower = _ratio(correct, expected)
        upper = _ratio(correct + anomaly_total, expected)
        gap = None if normalized is None or strict is None else normalized - strict
        scenario_50 = (
            None if expected == 0
            else Fraction(correct, expected) + RECOVERY_RATE * Fraction(anomaly_total, expected)
        )
        anomaly_rate = _ratio(anomaly_total, expected)
        top_anomaly_share = (
            None if anomaly_total == 0 else Fraction(max(anomalies), anomaly_total)
        )
        total_loss = expected - correct
        loss_incorrect_share = _ratio(wrong, total_loss)
        loss_anomaly_share = _ratio(anomaly_total, total_loss)
        interval_width = (
            None if upper is None or lower is None else upper - lower
        )

        results.append([
            model,
            _fmt(coverage), _fmt(normalized), _fmt(strict), _fmt(lower), _fmt(upper),
            _fmt(anomaly_rate), _fmt(gap), _fmt(scenario_50), _fmt(top_anomaly_share),
            _fmt(loss_incorrect_share), _fmt(loss_anomaly_share), _fmt(interval_width),
        ])
    if not results:
        raise InputError('输入文件只有表头，没有模型数据行')
    return results


def read_table(path: Path) -> list[list[str]]:
    try:
        with path.open('r', encoding='utf-8-sig', newline='') as f:
            return list(csv.reader(f))
    except FileNotFoundError as exc:
        raise InputError(f'找不到输入文件：{path}') from exc
    except UnicodeDecodeError as exc:
        raise InputError(f'输入文件不是有效的 UTF-8 编码：{path}') from exc
    except csv.Error as exc:
        raise InputError(f'CSV 解析失败：{exc}') from exc
    except OSError as exc:
        raise InputError(f'读取输入文件失败：{exc}') from exc


def write_table(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(OUTPUT_HEADER)
        writer.writerows(rows)


def run(input_path: str | Path, output_path: str | Path) -> list[list[str]]:
    src = Path(input_path)
    dst = Path(output_path)
    if src.resolve() == dst.resolve():
        raise InputError('输出路径不能与输入路径相同')
    rows = analyze_table(read_table(src))
    write_table(dst, rows)
    return rows


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print('用法：python analyze.py 输入.csv 输出.csv', file=sys.stderr)
        return 2
    try:
        run(args[0], args[1])
    except InputError as exc:
        print(f'输入错误：{exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())