# -*- coding: utf-8 -*-
"""模块 01 排名与显著性 分析器（接口 v2，V2.1 正式任务包）。

命令行:
    python analyze.py 输入.csv 输出.csv

输入表头（UTF-8，兼容 BOM，路径可含中文与空格）:
    模型,题型,共同有效数,共同正确数,仅本模型正确,仅9B正确

输出前缀（严格按序；末尾追加 alt_weighted / alt_rank 两项扩展指标）:
    model,macro,overall,rank_macro,rank_overall,weighted,p_vs_9b

规则说明:
- 仅标准库；导入本模块不运行主程序。
- 非法输入打印原因到 stderr 并以非零码退出。
- 率与差值输出小数（不加百分号）；零分母输出小写 null。
- 输出 CSV 固定 LF 行尾，不含时间戳与本地路径。
- 排名按未舍入值降序，并列同名次、下一名跳位；null 不参与排名。
- macro 为三题型得分率等权平均，缺少一类为 null；
  overall 为总正确数÷总有效数；weighted 为单选/多选/填空 60/20/20 加权。
- 同一题型各模型共同有效数必须一致（接口约定，禁止混用分母）。
- 模型名按去除首尾空白后判重：仅空白差异的拼写视为同一模型并报错，输出保留原始拼写。
- p_vs_9b: 合计三题型的"仅本模型正确"(b) 与"仅9B正确"(c)，n=b+c，
  对 Qwen3.5-9B 做双侧精确 McNemar：p = 2*P(X<=min(b,c)) 封顶 1；n=0 时 p=1。
  X~Bin(n,1/2) 用整数二项系数精确求和，避免大样本浮点溢出。
- 扩展: weighted_score()/ranks_desc() 支持任意题型权重（本包选用 0.4/0.3/0.3，
  取值理由见 report.md）。
"""
from __future__ import annotations

import csv
import sys
from fractions import Fraction
from pathlib import Path

TYPES = ('single_choice', 'multiple_choice', 'fill_blank')
REFERENCE_MODEL = 'Qwen3.5-9B'
HEADER = ['模型', '题型', '共同有效数', '共同正确数', '仅本模型正确', '仅9B正确']
OUT_HEADER = ['model', 'macro', 'overall', 'rank_macro', 'rank_overall',
              'weighted', 'p_vs_9b', 'alt_weighted', 'alt_rank']
WEIGHTS_MAIN = (0.6, 0.2, 0.2)      # 单选/多选/填空 60/20/20（任务指定）
WEIGHTS_ALT = (0.4, 0.3, 0.3)       # 扩展权重：理由见 report.md


class InputError(ValueError):
    """非法输入错误。"""


def _parse_count(cell, what):
    s = cell.strip()
    if s.startswith('+'):
        s = s[1:]
    if not s.isdigit():
        raise InputError(f'{what} 必须为非负整数，实际为 {cell!r}')
    return int(s)


def _check_weights(weights):
    """校验并规范化题型权重，返回 {题型: Fraction}。"""
    if isinstance(weights, dict):
        if not set(weights) <= set(TYPES):
            raise ValueError('权重键只能为三种题型: ' + ', '.join(TYPES))
        values = [weights.get(t, 0) for t in TYPES]
    else:
        values = list(weights)
        if len(values) != len(TYPES):
            raise ValueError(f'权重须为三个题型对应的数值，实际 {len(values)} 个')
    result = {}
    for t, v in zip(TYPES, values):
        try:
            f = Fraction(str(v))
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError(f'题型 {t} 的权重必须为有限数值: {v!r}') from exc
        if f < 0:
            raise ValueError(f'题型 {t} 的权重不能为负: {v!r}')
        result[t] = f
    if sum(result.values()) == 0:
        raise ValueError('权重之和必须大于 0')
    return result


def weighted_score(rates, weights):
    """按题型权重计算加权得分。rates: {题型: Fraction|None}。

    权重为 0 的题型缺失或零分母时不影响得分；
    权重为正的题型缺失或零分母时得分为 None。
    """
    w = _check_weights(weights)
    total = Fraction(0)
    for t in TYPES:
        if w[t] == 0:
            continue
        r = rates.get(t)
        if r is None:
            return None
        total += w[t] * r
    return total / sum(w.values())


def ranks_desc(values):
    """按未舍入值降序的竞赛排名：并列同名次、下一名跳位；None 不参与排名。"""
    result = [None] * len(values)
    order = sorted(((v, i) for i, v in enumerate(values) if v is not None),
                   key=lambda item: item[0], reverse=True)
    for pos, (v, i) in enumerate(order):
        if pos > 0 and v == order[pos - 1][0]:
            result[i] = result[order[pos - 1][1]]
        else:
            result[i] = pos + 1
    return result


def _binom_tail(n, k):
    """P(X<=k)，X~Bin(n, 1/2)。整数二项系数精确求和，避免浮点溢出。"""
    if k < 0:
        return Fraction(0)
    if k >= n:
        return Fraction(1)
    if k > n // 2:  # 对称化简，迭代不超过 n/2 次
        return Fraction(1) - _binom_tail(n, n - k - 1)
    coeff = 1  # C(n, 0)
    total = 0
    for i in range(k + 1):
        if i:
            coeff = coeff * (n - i + 1) // i
        total += coeff
    return Fraction(total, 2 ** n)


def mcnemar_p(b, c):
    """双侧精确 McNemar：p = 2*min(P(X<=min(b,c))) 封顶 1；无不一致对(n=0)时 p=1。"""
    n = b + c
    if n == 0:
        return Fraction(1)
    tail = _binom_tail(n, min(b, c))
    p = tail * 2
    return Fraction(1) if p > 1 else p


def _read_table(path):
    source = Path(path)
    try:
        with source.open('r', encoding='utf-8-sig', newline='') as f:
            rows = list(csv.reader(f))
    except OSError as exc:
        raise InputError(f'无法读取输入文件 {path}: {exc}') from exc
    except UnicodeError as exc:
        raise InputError(f'输入文件不是有效的 UTF-8 文本: {exc}') from exc
    except csv.Error as exc:
        raise InputError(f'CSV 解析失败: {exc}') from exc
    if not rows:
        raise InputError('输入文件为空')
    if rows[0] != HEADER:
        raise InputError('表头不符，期望: ' + ','.join(HEADER))
    if len(rows) == 1:
        raise InputError('表头之后缺少数据行')
    records = {}
    stripped_map = {}
    for line_no, row in enumerate(rows[1:], start=2):
        if len(row) != len(HEADER):
            raise InputError(f'第 {line_no} 行列数不符: 期望 {len(HEADER)} 列，实际 {len(row)} 列')
        model = row[0]
        if not model.strip():
            raise InputError(f'第 {line_no} 行模型名为空')
        stripped = model.strip()
        prev = stripped_map.get(stripped)
        if prev is not None and prev != model:
            raise InputError(f'第 {line_no} 行模型名 {model!r} 去除首尾空白后与已有模型名 '
                             f'{prev!r} 重复，请统一拼写')
        if prev is None:
            stripped_map[stripped] = model
        qtype = row[1].strip()
        if qtype not in TYPES:
            raise InputError(f'第 {line_no} 行题型 {row[1]!r} 不在支持范围: ' + '/'.join(TYPES))
        n = _parse_count(row[2], f'第 {line_no} 行 共同有效数')
        both = _parse_count(row[3], f'第 {line_no} 行 共同正确数')
        b = _parse_count(row[4], f'第 {line_no} 行 仅本模型正确')
        c = _parse_count(row[5], f'第 {line_no} 行 仅9B正确')
        # 注意: 共同有效数为全部模型同时有效的题数(排名分母)，
        # 而共同正确/独赢两列按各模型与 9B 的成对公共有效题统计，
        # 成对基可能大于共同有效数(如 27B 单选 7451+647+159=8257>8100)，
        # 因此除非负整数外不对四列做交叉大小约束。
        key = (model, qtype)
        if key in records:
            raise InputError(f'第 {line_no} 行键重复: 模型 {model!r} 题型 {qtype!r}')
        records[key] = (n, both, b, c)
    # 接口约定: 每个题型的分母是全部模型在该题型同时有效的题数，必须一致。
    for t in TYPES:
        denominators = {rec[0] for (_m, q), rec in records.items() if q == t}
        if len(denominators) > 1:
            raise InputError(f'题型 {t} 各模型共同有效数不一致: {sorted(denominators)}'
                             f'（接口要求同一题型分母一致，禁止混用分母）')
    return records


def _fmt_num(value):
    if value is None:
        return 'null'
    return f'{float(value):.6f}'


def _fmt_rank(value):
    if value is None:
        return 'null'
    return str(value)


def _fmt_p(p):
    """概率输出：>=1e-6 用 6 位小数；更小值用精确十进制科学计数法（防浮点下溢为 0）。"""
    if p is None:
        return 'null'
    if p == 0:
        return '0.000000'
    if p >= 1:
        return '1.000000'
    f = float(p)
    if f >= 1e-6:
        return f'{f:.6f}'
    # 防御性分支（经本程序内部调用不可达）：mcnemar_p 返回 Fraction(1) 或
    # Fraction(整数, 2**n)，约分后分母恒为 2 的幂；仅外部直接传入其他分母时才会进入。
    if p.denominator & (p.denominator - 1):
        return f'{f:.6e}'
    m = p.denominator.bit_length() - 1
    digits = str(p.numerator * 5 ** m).zfill(m + 1)
    i = next(idx for idx, ch in enumerate(digits) if ch != '0')
    mant = digits[i] + '.' + digits[i + 1:i + 7].ljust(6, '0')
    return f'{mant}e-{i}'


def _write_csv(path, header, rows):
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            writer = csv.writer(f, lineterminator='\n')
            writer.writerow(header)
            writer.writerows(rows)
    except OSError as exc:
        raise InputError(f'无法写入输出文件 {path}: {exc}') from exc


def analyze(source, target, weights_main=WEIGHTS_MAIN, weights_alt=WEIGHTS_ALT):
    """读取输入 CSV，计算全部指标并写入输出 CSV。返回结果结构供测试与报告使用。"""
    records = _read_table(source)
    models = []
    seen = set()
    for (model, _qtype) in records:
        if model not in seen:
            seen.add(model)
            models.append(model)
    has_ref = REFERENCE_MODEL in seen
    summary = {}
    for model in models:
        rates = {}
        b_total = c_total = n_total = both_total = 0
        for t in TYPES:
            rec = records.get((model, t))
            if rec is None:
                rates[t] = None
                continue
            n, both, b, c = rec
            b_total += b
            c_total += c
            n_total += n
            both_total += both
            rates[t] = None if n == 0 else Fraction(both, n)
        macro = None
        if all(rates[t] is not None for t in TYPES):
            macro = sum(rates[t] for t in TYPES) / len(TYPES)
        overall = None if n_total == 0 else Fraction(both_total, n_total)
        summary[model] = {
            'rates': rates,
            'macro': macro,
            'overall': overall,
            'weighted': weighted_score(rates, weights_main),
            'alt': weighted_score(rates, weights_alt),
            'p': mcnemar_p(b_total, c_total) if has_ref else None,
            'b': b_total,
            'c': c_total,
        }
    macro_ranks = ranks_desc([summary[m]['macro'] for m in models])
    overall_ranks = ranks_desc([summary[m]['overall'] for m in models])
    alt_ranks = ranks_desc([summary[m]['alt'] for m in models])
    for i, m in enumerate(models):
        summary[m].update(rank_macro=macro_ranks[i],
                          rank_overall=overall_ranks[i],
                          rank_alt=alt_ranks[i])
    rows = []
    for m in models:
        s = summary[m]
        rows.append([m,
                     _fmt_num(s['macro']),
                     _fmt_num(s['overall']),
                     _fmt_rank(s['rank_macro']),
                     _fmt_rank(s['rank_overall']),
                     _fmt_num(s['weighted']),
                     _fmt_p(s['p']),
                     _fmt_num(s['alt']),
                     _fmt_rank(s['rank_alt'])])
    _write_csv(target, OUT_HEADER, rows)
    return {'models': models, 'summary': summary, 'rows': rows}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print('用法: python analyze.py 输入.csv 输出.csv', file=sys.stderr)
        return 2
    try:
        analyze(args[0], args[1])
    except InputError as exc:
        print(f'错误: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
