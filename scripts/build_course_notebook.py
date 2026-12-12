"""Create a self-contained notebook with no questions or credentials."""
from pathlib import Path
import json
root=Path(__file__).resolve().parents[1]
src=(root/'scripts/class_eval_engine.py').read_text('utf8')
parser=src[src.index('def _strip_boxed'):src.index('def build_image_blocks')]
cells=[]
def add(s,md=False):
    x={'cell_type':'markdown' if md else 'code','metadata':{},'source':s.strip().splitlines(True)}
    if not md:
        x.update(outputs=[],execution_count=None)
    cells.append(x)

add("""# 全班文字评测 · 组长操作
先将本地 class_private/blind 里的 dev200 和 test 两个 JSONL 放到 MyDrive/EduMathBench_Course/inputs。仅上传盲测输入。先运行开发集，每次一个模型。模型或提示词变动时生成新的独立运行目录。首次部署前核对显卡、费率及可用时间。用完断开并删除运行时。""",True)
add("""from google.colab import drive
drive.mount('/content/drive')
import subprocess,sys,importlib.util
subprocess.run(['nvidia-smi'],check=True)
if not importlib.util.find_spec('vllm'):
    subprocess.check_call([sys.executable,'-m','pip','install','-q','vllm'])
""")
add("""# 选择模型，重新连接运行时后重跑本单元。在开发集比较结束后锁定统一模式。
MODELS = [
 'Qwen/Qwen3.5-9B','Qwen/Qwen2.5-7B-Instruct','Qwen/Qwen3.5-27B',
 'Qwen/Qwen3.5-0.8B','Qwen/Qwen3.5-2B','Qwen/Qwen3.5-4B',
 'Qwen/Qwen2.5-14B-Instruct','internlm/internlm2_5-7b-chat',
 '01-ai/Yi-1.5-9B-Chat','mistralai/Mistral-7B-Instruct-v0.3',
 'deepseek-ai/DeepSeek-R1-Distill-Qwen-7B']
INDEX = 0
PHASE = 'compare' # compare 两套各200题 / pilot 前30题 / test 正式
FROZEN = '' # pilot 和 test 需要填 direct 或 brief
RUN = 'r01'
BATCH = 32
MODEL = MODELS[INDEX]
print(MODEL,PHASE,FROZEN)
""")
add("""import re, json, hashlib, unicodedata, os, time, sys, subprocess, importlib.metadata
from typing import Any
from pathlib import Path
from huggingface_hub import model_info
""" +parser)
add(r"""
base=Path('/content/drive/MyDrive/EduMathBench_Course')
assert PHASE in ['pilot','compare','test'] and re.fullmatch('[a-zA-Z0-9_-]+',RUN)
assert PHASE=='compare' or FROZEN in ['direct','brief']
split='test' if PHASE=='test' else 'dev200'
path=base/'inputs'/f'class_blind_{split}.jsonl'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
items=[json.loads(x) for x in path.read_text('utf8').splitlines()]
assert len(items)==len({x['id'] for x in items})==(10000 if split=='test' else 200)
assert all(set(q)=={'id','question','question_type','choices'} for q in items)
if PHASE=='pilot': items=items[:30]
revision=model_info(MODEL).sha
gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader,nounits'],text=True).splitlines()[0]
print('输入 SHA-256',sha(path),'模型版本',revision,'GPU',gpu)
if '27B' in MODEL: assert int(gpu.split(',')[-1])>=68000,'请换用大显存卡'
""")
add("""核对上面打印的输入摘要和本地 manifest.json。以下单元将下载模型权重并使用 GPU。显存不足或模型架构、模板不兼容时停止并记录错误。更换模型需先释放旧运行时。""",True)
add(r"""
from vllm import LLM, SamplingParams
if 'llm' in globals():
    assert loaded==(MODEL,revision),'请先重启运行时'
else:
    llm=LLM(model=MODEL, revision=revision, max_model_len=8192, dtype='auto', seed=42,
            gpu_memory_utilization=0.90,max_num_seqs=BATCH)
    loaded=(MODEL,revision)
tok=llm.get_tokenizer()
print('实际精度',llm.llm_engine.model_config.dtype if hasattr(llm.llm_engine,'model_config') else 'auto')
""")
add(r"""
def execute(mode):
    assert loaded==(MODEL,revision)
    dest=base/'results'/PHASE/(MODEL.split('/')[-1]+'_'+mode+'_'+RUN)
    dest.mkdir(parents=True,exist_ok=True)
    enc=lambda v:json.dumps(v,ensure_ascii=False)
    def write(p,text):
        tmp=p.with_suffix('.tmp')
        tmp.write_text(text,encoding='utf8')
        os.replace(tmp,p)
    instruction='只写最终答案。' if mode=='direct' else '先给简短依据，再换行写最终答案。'
    rules={'single_choice':'单选，只写一个实际选项字母。',
           'multiple_choice':'多选，写全部选项字母，英文逗号隔开。',
           'fill_blank':'填空，按空位顺序填写，多空之间用中文分号隔开。'}
    def prompt(q):
        opts=''.join('\n'+k+'. '+v for k,v in (q['choices'] or {}).items())
        t=instruction+rules[q['question_type']]+'最后一行以“最终答案：”开头。\n'+q['question']+opts
        extra={'enable_thinking':False} if 'Qwen3.5' in MODEL else {}
        return tok.apply_chat_template([{'role':'user','content':t}],tokenize=False,add_generation_prompt=True,**extra)
    cfg=dict(model=MODEL,revision=revision,mode=mode,phase=PHASE,seed=42,temperature=0,
             max_tokens=2048,precision=str(getattr(getattr(llm.llm_engine,'model_config',None),'dtype','auto')),
             vllm=importlib.metadata.version('vllm'),batch=BATCH,input_sha256=sha(path),
             template_sha256=hashlib.sha256(prompt(dict(question='样例',choices={},question_type='single_choice')).encode()).hexdigest(),
             rules=rules,thinking_request='disabled' if 'Qwen3.5' in MODEL else 'default',protocol='course-v1')
    cp=dest/'run_config.json'
    if cp.exists(): assert json.loads(cp.read_text())==cfg,'配置变化，请新建 RUN'
    else: write(cp,enc(cfg))
    params=SamplingParams(temperature=0,max_tokens=2048,seed=42)
    allrows=[]
    for start in range(0,len(items),BATCH):
        batch=items[start:start+BATCH]
        part=dest/f'part_{start:05d}.json'
        if not part.exists():
            prompts=[prompt(q) for q in batch]
            t=time.monotonic()
            outputs=llm.generate(prompts,params,use_tqdm=False)
            dt=time.monotonic()-t
            rows=[]
            for q,o in zip(batch,outputs,strict=True):
                out=o.outputs[0]
                text=out.text
                clean=text.rsplit('</think>',1)[-1].strip()
                if '<think>' in clean: clean=''
                if q['question_type']=='fill_blank':
                    match=re.search(r'(?:^|\n)\s*最终答案\s*[:：]\s*([^\n]+)\s*$',clean)
                    value=match[1].strip() if match else (clean if '\n' not in clean and mode=='direct' and out.finish_reason!='length' else '')
                    parsed=dict(status='ok',answer=value,reason='fill') if value else dict(status='parse_failure',answer=None,reason='empty_response' if not clean else 'missing_final')
                else:
                    parsed=parse_typed_answer(q['question_type'],clean,valid_choices=list(q['choices']))
                rows.append(dict(id=q['id'],model=MODEL,**parsed,content=text,finish_reason=out.finish_reason,
                                 output_tokens=len(out.token_ids),prompt_tokens=len(o.prompt_token_ids)))
            write(part,enc(dict(rows=rows,gpu=gpu,seconds=dt)))
        partdata=json.loads(part.read_text())
        assert [x['id'] for x in partdata['rows']]==[q['id'] for q in batch]
        allrows.extend(partdata['rows'])
        print(len(allrows),len(items),partdata['seconds'],flush=True)
    write(dest/'predictions.jsonl',''.join(enc(x)+'\n' for x in allrows))
    write(dest/'run_summary.json',enc(dict(model=MODEL,backend_type='vllm',synthetic=False,input_sha256=sha(path),
        total=len(allrows),gpu=gpu,output_tokens=sum(r['output_tokens'] for r in allrows),
        seconds=sum(json.loads(p.read_text())['seconds'] for p in dest.glob('part_*.json')))))
    print('完成',dest,'解析成功',sum(x['status']=='ok' for x in allrows))
for mode in (['direct','brief'] if PHASE=='compare' else [FROZEN]):
    execute(mode)
""")
add("""将每轮的 run_config.json、run_summary.json 和 predictions.jsonl 三个文件分别下载，按原目录名放进本地对应 inbox。pilot 只用于排查环境，不能放入评分目录。断开并删除运行时，避免继续计费。""",True)
for c in cells:
    if c['cell_type']=='code':
        compile(''.join(c['source']),'<cell>','exec')
(root/'notebooks/course_text_eval.ipynb').write_text(json.dumps(dict(cells=cells,nbformat=4,nbformat_minor=4,
    metadata={'accelerator':'GPU','kernelspec':{'name':'python3','display_name':'Python 3'}}),ensure_ascii=False,indent=1),encoding='utf8')
