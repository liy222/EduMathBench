"""Local runner for a reviewed, single-member contribution. Python 3.10+."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def check(folder, source):
    folder = Path(folder).resolve()
    source = Path(source).resolve()
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    for name in ['analyze.py', 'test_analyze.py', 'example.csv']:
        require((folder/name).is_file(), '缺少 '+name)
    def rows(path):
        with path.open(encoding='utf-8-sig', newline='') as f:
            tab = list(csv.reader(f))
        require(len(tab)>1 and len(tab[0])>=2 and len(set(tab[0]))==len(tab[0])
                and all(len(row)==len(tab[0]) for row in tab), path.name+' 需要表头和有效数据')
        return tab
    demo = folder/'example.csv'
    original = source.read_bytes()
    require(rows(demo)[0]==rows(source)[0], '示例和正式表头不一致')
    require(rows(demo)!=rows(source), '需另写公开的自编示例')
    suite = """import unittest
s=unittest.defaultTestLoader.loadTestsFromName('test_analyze')
r=unittest.TextTestRunner(verbosity=2).run(s)
raise SystemExit(0 if r.wasSuccessful() and r.testsRun-len(r.skipped)-len(r.expectedFailures)>=5 else 1)"""
    def run(*args):
        subprocess.run([sys.executable,'-B','-X','utf8',*args],cwd=folder,check=True,timeout=60)
    print('最终检查须至少 5 个通过的测试，含扩展测试。')
    run('-c',suite)
    with tempfile.TemporaryDirectory() as tmp:
        def compute(inp, name):
            target = Path(tmp)/name
            run('analyze.py', str(inp),str(target))
            rows(target)
            return target.read_bytes()
        compute(demo,'example_result.csv')
        result = compute(source,'a.csv')
        from team_api import validate
        validate(int((folder/'module.id').read_text('utf-8-sig')),source,Path(tmp)/'a.csv')
        require(result==compute(source,'b.csv'), '同一输入两次结果不一致')
        require(source.read_bytes()==original, '输入被改动')
    digest = lambda data: hashlib.sha256(data).hexdigest()
    meta={'input':digest(original.decode('utf-8-sig').encode())[:12],
          'result_sha256':digest(result),'python':sys.version.split()[0],
          'files':{n:digest((folder/n).read_bytes()) for n in ['analyze.py','test_analyze.py','example.csv']}}
    (folder/'result.csv').write_bytes(result)
    (folder/'check.json').write_text(json.dumps(meta,indent=2),encoding='utf8')
    return meta


if __name__=='__main__':
    base=Path(__file__).resolve().parent
    try:
        info=check(base,base/'核对数据.csv')
        print('通过运行检查。请复算两个数字，核对报告。结果摘要',info['result_sha256'])
    except Exception as exc:
        print('检查未通过。请补齐文件并检查上方报错。',exc)
        sys.exit(1)
