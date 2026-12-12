import csv
import tempfile
import unittest
from pathlib import Path
from scripts.team_api import HEADERS, OUTPUTS, validate
from run_analysis import report

class Interface(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.a=self.root/'in.csv'
        self.b=self.root/'out.csv'

    def write(self,i,src,out):
        for path,row,header in [(self.a,src,HEADERS[i]),(self.b,out,OUTPUTS[i])]:
            with path.open('w',encoding='utf-8-sig',newline='') as f:
                csv.writer(f).writerows([header.split(','),row])

    def test_audit_blocks(self):
        self.write(5,['A','single_choice',1,1,0,0,1,1,1,1],['A',1,1,'false'])
        with self.assertRaises(ValueError):validate(5,self.a,self.b)

    def test_key(self):
        self.write(2,['A',1,1,0,0,0,1,0,0],['B',1,1])
        with self.assertRaises(ValueError):validate(2,self.a,self.b)

    def test_scale(self):
        self.write(2,['A',1,1,0,0,0,1,0,0],['A',100,1])
        with self.assertRaises(ValueError):validate(2,self.a,self.b)

    def test_joint(self):
        m='Qwen3.5-4B'
        samples=[
           ([m,'single_choice',1,1,0,0],[m,1,1,1,1,1,1]),
           (['A','历史','初中',1,1,0,0,0],['历史','初中',1,0]),
           ([m,1,1,0,0,0,1,0,0],[m,1,1]),
           ([m,1,1,0,0,0,0,0,0,1],[m,1,1,1,1,1]),
           ([4,9,'single_choice',1,1,0,0,0,'auto','auto',1,2],[4,9,0,0,1]),
           ([m,'single_choice',1,1,0,0,1,1,1,1],[m,1,1,'true'])]
        tables={}
        for i,(src,result) in enumerate(samples):
            self.write(i,src,result)
            tables[i+1]=validate(i,self.a,self.b)
        report(tables,self.root)
        self.assertIn('初中单选',(self.root/'index.html').read_text('utf8'))
        tables[4][1][0]='OTHER'
        with self.assertRaises(ValueError):report(tables,self.root)
