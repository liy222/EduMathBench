import json,sys,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import course_round as c
from course_verify import verify

def q(t,i,g):
    return dict(id=str(i),question_type=t,subject='数学',school_stage='初中',
                choices={} if t==c.F else dict.fromkeys('ABCDE','x'),answers=g)
def ans(a):
    return dict(status='ok',answer=a)
class CourseTest(unittest.TestCase):
    def test_grade(self):
        a=q(c.S,1,['E'])
        self.assertEqual(c.grade(a,ans('E'))['score'],1)
        self.assertEqual(c.grade(a,ans('G'))['loss_reason'],'invalid_format')
        b=q(c.M,2,['A','D'])
        for value,expected in [(['D','A'],None),(['A'],'missing_options'),(['A','B','D'],'extra_options'),(['B'],'missing_and_extra_options')]:
            self.assertEqual(c.grade(b,ans(value))['loss_reason'],expected)
        f=q(c.F,3,['3','5'])
        for value,expected in [('３； 5',1),('5;3',0),('3',0)]:
            self.assertEqual(c.grade(f,ans(value))['score'],expected)
    def test_null(self):
        qs=[q(t,i,['A']) for i,t in enumerate(c.TYPES)]
        ps=[c.grade(x,None) for x in qs]
        s=c.summary(qs,ps)
        self.assertIsNone(s['macro_by_type'])
        verify(qs,dict(summary=s,predictions=ps))
        s['valid']=1
        with self.assertRaises(ValueError):verify(qs,dict(summary=s,predictions=ps))
    def test_ladder(self):
        qs=[q(t,i,['A']) for i,t in enumerate(c.TYPES)]
        runs=[]
        for size in c.SIZES:
            ps=[c.grade(x,ans('A')) for x in qs]
            if size=='4':ps[0]=c.grade(qs[0],dict(status='timeout'))
            runs.append(dict(split='test',config={},model_id='Qwen3.5-'+size+'B',run_id='unit',predictions=ps,summary=c.summary(qs,ps)))
        self.assertEqual(len(c.member_tables(qs,runs)[5]),15)
        self.assertEqual(c.member_tables(qs,runs)[5][0][4],0)
    def test_notebook(self):
        cells=c.read(c.ROOT/'notebooks/course_text_eval.ipynb')['cells']
        env={}
        for cell in cells:
            if cell['cell_type']=='code':
                code=''.join(cell['source'])
                compile(code,'test','exec')
                if 'def parse_typed_answer' in code:
                    exec(code.replace('from huggingface_hub import model_info',''),env)
        self.assertEqual(env['parse_typed_answer'](c.S,'最终答案：E',list('ABCDE'))['answer'],'E')
    def test_round(self):
        qs=[q(t,i,['A']) for i,t in enumerate(c.TYPES)]
        with tempfile.TemporaryDirectory() as d,patch.object(c,'PRIVATE',Path(d)):
            p=Path(d)/'unit'
            c.save(c.blind('test'),'dummy')
            cfg=dict(model='unit',phase='test',mode='direct',input_sha256=c.digest(c.blind('test')),revision='unit')
            c.save(p/'run_summary.json',c.js(cfg))
            c.save(p/'run_config.json',c.js(cfg))
            rows=[dict(id=x['id'],model='unit',**ans('A')) for x in qs]
            def run():
                c.save(p/'predictions.jsonl','\n'.join(map(c.js,rows)))
                return c.score(p,'test',qs)[1]
            result=run()
            verify(qs,result)
            rows.append(rows[0])
            with self.assertRaises(ValueError):run()
            rows.pop()
            rows.pop()
            with self.assertRaises(ValueError):run()
