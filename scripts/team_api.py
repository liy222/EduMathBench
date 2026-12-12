"""Shared interface for the six analysis contributions. No private data."""
import csv
import math
from pathlib import Path

HEADERS = [
    '模型,题型,共同有效数,共同正确数,仅本模型正确,仅9B正确',
    '模型,学科,学段,两模型共同有效数,共同答对,仅9B正确,仅7B正确,共同答错',
    '模型,共同有效数,全对,仅漏选,仅多选,漏选且多选,TP,FP,FN',
    '模型,应测,有效正确,有效答错,漏答,未尝试,请求失败,无法解析,格式错误,严格匹配正确',
    '较小规模B,较大规模B,题型,五档共同有效,两档都对,从错到对,从对到错,两档都错,小模型精度,大模型精度,小模型全轮秒数,大模型全轮秒数',
    '模型,题型,应测,逐题正确,逐题答错,逐题异常,报告有效,报告题型率,报告总准确率,报告宏平均',
]
# Each required column is consumed by the joint report.
OUTPUTS = [
    'model,macro,overall,rank_macro,rank_overall,weighted,p_vs_9b',
    'subject,stage,n,delta',
    'model,exact,micro_f1',
    'model,coverage,normalized,strict,lower,upper',
    'small,large,net_macro,regressions,seconds_delta',
    'model,macro,overall,passed',
]
DETAILS = [
    '每模型一行。weighted 为三题型 60/20/20 得分。合计三题型的两列独赢计数，对比 Qwen3.5-9B 做双侧精确 McNemar 检验。用二项分布 p=0.5 的较小尾概率乘2并封顶1，无不一致对时 p=1。检验针对共同有效题总体，不能解释为宏平均显著性。注明多重比较局限。',
    '每个原始学科和学段组合一行。n 为共同有效数，delta 为9B减7B的得分率差。总体和等权汇总另放报告，勿在输出重复加行。',
    '每模型一行。exact 是完全匹配率。用所有共同有效多选题的选项总数求 micro_f1=2TP/(2TP+FP+FN)，比较两类指标的排名变化；TP 是正确选中的选项数，FP 为多选项数，FN 为漏选项数。',
    '每模型一行。normalized 和 strict 都以有效数为分母。严格匹配按已提取的有序字符串与原答案逐字比较，规范化仅指课程现有规则。解释两项差距，不能回改正式分数。lower 和 upper 为应测分母下的两种极端得分。',
    '每个相邻规模组合一行，small 和 large 直接沿用规模字符串。regressions 为三类回退总数，seconds_delta 为大减小的全轮秒差。时间在三行重复，只取一次；缺测填 null，硬件或精度不同不得归因为纯规模效应。合并后与01的共同样本排名、02的基础模型学段差异一起解释，三个范围不得混算。',
    '每模型一行。macro 和 overall 为独立复算值，passed 为小写 true 或 false。发现评分差异输出 false 并增加定位列，不能直接复制原分数。总入口将阻止验收失败的数据进入后续分析。',
]
KEYS=[(0,), (1,2), (0,), (0,), (0,1), (0,)]

def table(p):
    with Path(p).open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.reader(f))
    if len(rows)<2 or len(set(rows[0]))!=len(rows[0]) or any(len(r)!=len(rows[0]) for r in rows):
        raise ValueError(f'{p} 表格不完整')
    return rows

def validate(i,source,result):
    src=table(source)
    out=table(result)
    cols=OUTPUTS[i].split(',')
    if src[0]!=HEADERS[i].split(',') or out[0][:len(cols)]!=cols:
        raise ValueError('表头不符 '+OUTPUTS[i])
    expected={tuple(row[k] for k in KEYS[i]) for row in src[1:]}
    keys=[tuple(row[:len(KEYS[i])]) for row in out[1:]]
    if set(keys)!=expected or len(keys)!=len(expected):
        raise ValueError('结果键重复或与输入不一致')
    for row in out[1:]:
        for col,v in list(zip(cols,row))[len(KEYS[i]):]:
            if col=='passed':
                if v!='true':
                    raise ValueError('06 审计未通过 '+row[0])
            elif v=='null':
                if col in ('n','regressions'):
                    raise ValueError(col)
            else:
                x=float(v)
                if not math.isfinite(x):
                    raise ValueError(col)
                if col in ('rank_macro','rank_overall','n','regressions'):
                    if not x.is_integer() or x<int(col.startswith('rank')):
                        raise ValueError(col)
                elif col!='seconds_delta' and not (-int(col in ('delta','net_macro'))<=x<=1):
                    raise ValueError(col+' 请用小数而非百分数')
    return out
