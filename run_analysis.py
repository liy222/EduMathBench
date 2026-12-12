"""Run the member contributions independently or as a single audited report."""
import argparse
import json
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path
from scripts.team_api import validate

ROOT=Path(__file__).resolve().parent
ORDER=(6,1,2,3,4,5)

def module(n):
    return ROOT/'analysis'/f'member{n:02}'

def evaluate(n,folder,path,target):
    for name in ('analyze.py','example.csv','test_analyze.py','report.md','check.json','example_result.csv'):
        if not (folder/name).is_file():
            raise ValueError(f'{folder} 缺少 {name}')
    def run(*args):
        subprocess.run([sys.executable,'-B','-X','utf8',*args],cwd=folder,check=True,timeout=90)
    run('-c',"""import unittest
s=unittest.defaultTestLoader.loadTestsFromName('test_analyze')
r=unittest.TextTestRunner(verbosity=2).run(s)
raise SystemExit(0 if r.wasSuccessful() and r.testsRun-len(r.skipped)-len(r.expectedFailures)>=5 else 1)""")
    from scripts.team_api import table
    with tempfile.TemporaryDirectory() as tmp:
        public=Path(tmp)/'sample.csv'
        run('analyze.py',str(folder/'example.csv'),str(public))
        if validate(n-1,folder/'example.csv',public)!=table(folder/'example_result.csv'):
            raise ValueError('公开样例无法复现')
        for attempt in range(2):
            file=Path(tmp)/f'run{attempt}.csv'
            run('analyze.py',str(path),str(file))
            data=validate(n-1,path,file)
            if attempt and data!=old:
                raise ValueError('重复运行结果不一致')
            old=data
        if path!=folder/'example.csv':
            import hashlib
            meta=json.loads((folder/'check.json').read_text('utf-8-sig'))
            sig=hashlib.sha256(path.read_text('utf-8-sig').encode()).hexdigest()[:12]
            if sig!=meta['input'] or hashlib.sha256(file.read_bytes()).hexdigest()!=meta['result_sha256']:
                raise ValueError('正式输入或结果指纹与成员运行记录不同')
        target.write_bytes(file.read_bytes())
    return data

def report(tables,out):
    parts=['<!doctype html><meta charset="utf-8"><title>联合分析</title><style>body{font:16px/1.7 sans-serif;margin:4%;color:#17334b}table{border-collapse:collapse}td,th{padding:7px;border:1px solid #cedbe1}th{background:#eaf5fa}</style><h1>全班评测 · 联合分析</h1>']
    if set(tables)==set(ORDER):
        def models(n):
            return {r[0] for r in tables[n][1:]}
        if any(models(n)!=models(6) for n in (1,3,4)):
            raise ValueError('跨模块模型清单不一致')
        macro={r[0]:r[1] for r in tables[1][1:]}
        pair=[(r[0],r[1],r[2]) for r in tables[5][1:]]
        parts.append('<h2>规模与样本范围</h2>01 的宏平均使用全部模型共同有效题，05 的增量使用五档共同有效题，02 只比较两个基础模型的单选题。')
        for lo,hi,net in pair:
            def score(s):
                return next((v for k,v in macro.items() if k.lower().removesuffix('-fp8')==f'qwen3.5-{s}b'),'未匹配')
            parts.append('<p>'+escape(f'{lo}B → {hi}B　全模型共同样本宏平均 {score(lo)} → {score(hi)}　五档净增 {net}')+'</p>')
        for stage in sorted({r[1] for r in tables[2][1:]}):
            rows=[r for r in tables[2][1:] if r[1]==stage and r[3]!='null']
            n=sum(int(r[2]) for r in rows)
            delta=sum(int(r[2])*float(r[3]) for r in rows)/n if n else None
            parts.append('<p>'+escape(f'{stage}单选 9B 减 7B　n={n}　差值 {delta}')+'</p>')
    for n,rows in tables.items():
        parts.append(f'<h2>模块 {n:02}</h2><table>')
        for j,row in enumerate(rows):
            tag='td' if j else 'th'
            parts.append('<tr>'+''.join(f'<{tag}>{escape(v)}</{tag}>' for v in row)+'</tr>')
        parts.append('</table>')
    (out/'index.html').write_text(''.join(parts),encoding='utf8')

def main():
    p=argparse.ArgumentParser()
    opt=p.add_mutually_exclusive_group(required=True)
    opt.add_argument('--all',action='store_true')
    opt.add_argument('--available',action='store_true')
    opt.add_argument('--member',type=int,choices=ORDER)
    p.add_argument('--inputs',type=Path)
    a=p.parse_args()
    if a.inputs and not a.all:
        p.error('正式输入必须使用 --all')
    todo=[a.member] if a.member else [n for n in ORDER if a.all or module(n).exists()]
    if not todo:
        print('尚无成员模块，仅进行公共接口测试')
        return
    missing=[n for n in todo if not module(n).is_dir()]
    if missing:
        p.error(f'尚未交付的模块 {missing}')
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)
        tables={}
        for n in todo:
            src=(a.inputs/f'{n:02}.csv').resolve() if a.inputs else module(n)/'example.csv'
            tables[n]=evaluate(n,module(n),src,out/f'{n:02}.csv')
        if a.all or a.available:
            if a.inputs:
                if len(tables[6])!=12:
                    raise ValueError('正式批次须含11个模型')
                report(tables,out)
            elif len(todo)==6:
                print('各自编样例独立验收；跨模块同一批次对接请使用 --all --inputs')
        if a.inputs:
            import shutil
            dest=a.inputs.resolve().parent/'联合结果'
            if dest.exists():
                raise FileExistsError('请保留历史结果并改用新批次')
            shutil.copytree(out,dest)
            print(dest)
        print('通过模块',todo)

if __name__=='__main__':
    main()
