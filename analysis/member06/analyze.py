"""模块 06：独立评分审计（接口 v2）。

只使用逐题计数重算分母、题型率、总体准确率和宏平均：
先遮住报告列，再打开核对。不导入、不复用主项目评分模块。

用法：python analyze.py 输入.csv 输出.csv
"""
from __future__ import annotations

import csv
import sys
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

TYPES = ('single_choice', 'multiple_choice', 'fill_blank')
HEADER = ['模型', '题型', '应测', '逐题正确', '逐题答错', '逐题异常',
          '报告有效', '报告题型率', '报告总准确率', '报告宏平均']
BASE_COLUMNS = ['model', 'macro', 'overall', 'passed']
EXTRA_COLUMNS = ['max_type_gap', 'max_total_gap', 'count_ok', 'round_ok']
TOL = Decimal('0.000001')        # 接口容差：十进制绝对差超过它即为评分差异
ROUND_TOL = Decimal('0.000000001')  # 舍入核对容差，区分“六位小数舍入”和“真实偏差”


class InputError(Exception):
    """输入不符合接口 v2，需要非零退出并说明原因。"""


def _as_int(text, where):
    try:
        value = int(text)
    except (TypeError, ValueError):
        raise InputError(f'{where} 不是整数: {text!r}')
    if value < 0:
        raise InputError(f'{where} 为负数: {value}')
    return value


def _as_value(text, where):
    """报告列取值，允许小写 null；按十进制精确解析，避免浮点表示影响容差判定。"""
    text = (text or '').strip()
    if text in ('', 'null'):
        return None
    try:
        value = Decimal(text)
    except ArithmeticError:
        raise InputError(f'{where} 不是数值: {text!r}')
    if not value.is_finite():
        raise InputError(f'{where} 不是有限数值: {text!r}')
    return value


def load(path):
    """读取并校验输入表，返回按出现顺序排列的记录。"""
    path = Path(path)
    with path.open(encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.reader(handle))
    if not rows:
        raise InputError('输入为空')
    if rows[0] != HEADER:
        raise InputError('表头不符合接口 v2')
    records = []
    seen = set()
    for number, row in enumerate(rows[1:], start=2):
        where = f'第 {number} 行'
        if len(row) != len(HEADER):
            raise InputError(f'{where} 列数为 {len(row)}，应为 {len(HEADER)}')
        model, kind = row[0].strip(), row[1].strip()
        if not model:
            raise InputError(f'{where} 模型名为空')
        if kind not in TYPES:
            raise InputError(f'{where} 题型未知: {kind!r}')
        if (model, kind) in seen:
            raise InputError(f'{where} 重复的模型与题型: {model}/{kind}')
        seen.add((model, kind))
        records.append({
            'model': model,
            'type': kind,
            'need': _as_int(row[2], f'{where} 应测'),
            'correct': _as_int(row[3], f'{where} 逐题正确'),
            'wrong': _as_int(row[4], f'{where} 逐题答错'),
            'abnormal': _as_int(row[5], f'{where} 逐题异常'),
            'rep_valid': _as_int(row[6], f'{where} 报告有效'),
            'rep_rate': _as_value(row[7], f'{where} 报告题型率'),
            'rep_overall': _as_value(row[8], f'{where} 报告总准确率'),
            'rep_macro': _as_value(row[9], f'{where} 报告宏平均'),
        })
    if not records:
        raise InputError('没有数据行')
    return records


def _decimal(value):
    """把 Fraction/int 转成 Decimal（50 位精度足够区分 1e-6 边界）。"""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    with localcontext() as context:
        context.prec = 50
        return Decimal(value.numerator) / Decimal(value.denominator)


def _gap(actual, reported):
    """两个可能为 null 的比值之间的十进制绝对差；存在性不一致时记 1。"""
    if actual is None or reported is None:
        return Decimal(0) if actual is reported else Decimal(1)
    return abs(_decimal(actual) - reported)


def _fmt(value):
    """小数或小写 null，固定 LF 输出时不引入本地格式。"""
    if value is None:
        return 'null'
    text = f'{_decimal(value):.10f}'.rstrip('0').rstrip('.')
    return text or '0'


def audit(records):
    """逐模型复算并核对，返回（表头，数据行）。"""
    order = []
    grouped = {}
    for record in records:
        if record['model'] not in grouped:
            grouped[record['model']] = []
            order.append(record['model'])
        grouped[record['model']].append(record)

    result = []
    locate_rows = {}
    for model in order:
        group = grouped[model]
        issues = []
        rounding_ok = 1
        rates = {}
        valid_counts = {}
        for record in group:
            kind = record['type']
            valid = record['need'] - record['abnormal']
            counted = record['correct'] + record['wrong'] + record['abnormal']
            if counted != record['need'] or valid < 0:
                issues.append('count')
                valid = max(valid, 0)
            valid_counts[kind] = valid
            if record['rep_valid'] != valid:
                issues.append('valid')
            rate = Fraction(record['correct'], valid) if valid else None
            rates[kind] = rate
            if _gap(rate, record['rep_rate']) > TOL:
                issues.append('type_rate')
            if not _rounds(rate, record['rep_rate']):
                rounding_ok = 0

        total_valid = sum(valid_counts.values())
        total_correct = sum(record['correct'] for record in group)
        overall = Fraction(total_correct, total_valid) if total_valid else None
        if set(valid_counts) == set(TYPES) and all(valid_counts.values()):
            macro = sum(rates[kind] for kind in TYPES) / len(TYPES)
        else:
            macro = None

        gaps_type = []
        gaps_total = []
        for record in group:
            gaps_type.append(_gap(rates[record['type']], record['rep_rate']))
            gaps_total.append(_gap(overall, record['rep_overall']))
            gaps_total.append(_gap(macro, record['rep_macro']))
            if _gap(overall, record['rep_overall']) > TOL:
                issues.append('overall')
            if _gap(macro, record['rep_macro']) > TOL:
                issues.append('macro')

        unique = sorted(set(issues))
        passed = not unique
        locate_rows[model] = ','.join(unique)
        count_ok = 1 if 'count' not in unique else 0
        result.append({
            'model': model,
            'macro': _fmt(macro),
            'overall': _fmt(overall),
            'passed': 'true' if passed else 'false',
            'max_type_gap': _fmt(max(gaps_type)),
            'max_total_gap': _fmt(max(gaps_total)),
            'count_ok': str(count_ok),
            'round_ok': str(rounding_ok),
        })

    columns = BASE_COLUMNS + EXTRA_COLUMNS
    if any(row['passed'] == 'false' for row in result):
        columns = columns + ['locate']
    for row in result:
        row['locate'] = locate_rows[row['model']]
    return columns, result


def _rounds(actual, reported):
    """报告值是否等于按六位小数舍入的结果（不要求一定保留六位）。"""
    if actual is None or reported is None:
        return actual is reported
    with localcontext() as context:
        context.prec = 50
        rounded = _decimal(actual).quantize(Decimal('0.000001'))
    return abs(rounded - reported) <= ROUND_TOL


def run(source, target):
    columns, rows = audit(load(source))
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[column] for column in columns])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print('用法: python analyze.py 输入.csv 输出.csv', file=sys.stderr)
        return 2
    try:
        run(argv[0], argv[1])
    except (InputError, OSError) as exc:
        print(f'错误: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())