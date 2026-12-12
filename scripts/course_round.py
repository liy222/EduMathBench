"""Offline course preparation, scoring and member exports. Standard library only."""
import csv, hashlib, io, json, random, re, sys, unicodedata
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'class_private'
TEAM = ROOT / 'team'
S, M, F = TYPES = ('single_choice','multiple_choice','fill_blank')
FAIL = ('missing_prediction','not_attempted','request_failed','parse_error','invalid_format')
NAMES = ['数据分布','单选分析','多选分析','填空分析','规模实验','结果验收']
SIZES = ('0.8','2','4','9','27')

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def save(p, text):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(text.encode('utf8'))

def js(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False)

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def source(split):
    return ROOT/'测试版'/f'{split}.json'

def blind(split):
    return PRIVATE/'blind'/f'class_blind_{split}.jsonl'

def prepare():
    ids, counts, manifest = set(),Counter(),{}
    for split, n in [('train',10000),('dev',1000),('test',10000)]:
        data = read(source(split))
        require(len(data)==n,split)
        lines=[]
        for r in data:
            k,i = r['question_type'],r['id']
            require(i and i not in ids and k in TYPES and r['question'].strip(),i)
            ids.add(i)
            require(r['answers'] and (k==F or (set(r['answers'])<=set(r['choices']) and
                (k!=S or len(r['answers'])==1))), i)
            counts[split,r['school_stage'],r['subject'],k]+=1
            lines.append({key:r[key] for key in ('id','question_type','question','choices')})
        if split=='dev':
            rng=random.Random(20261213)
            groups=defaultdict(list)
            for r,b in zip(data,lines):
                if b['question_type']==S:
                    groups[r['school_stage'],r['subject']].append(b)
            quota={g:len(v)*141/941 for g,v in groups.items()}
            take={g:int(q) for g,q in quota.items()}
            for g in sorted(groups,key=lambda g:take[g]-quota[g])[:141-sum(take.values())]:
                take[g]+=1
            sample=[r for r in lines if r['question_type']!=S]
            for g in groups:
                sample.extend(rng.sample(groups[g],take[g]))
            rng.shuffle(sample)
            require(len(sample)==200,'dev200')
            save(blind('dev200'),''.join(js(r)+'\n' for r in sample))
        save(blind(split),''.join(js(r)+'\n' for r in lines))
        manifest[split]={'count':n,'source':digest(source(split)),'blind':digest(blind(split))}
    manifest['dev200']={'count':200,'blind':digest(blind('dev200'))}
    save(PRIVATE/'manifest.json',json.dumps(manifest,indent=2))
    return [list(g)+[v] for g,v in sorted(counts.items())]

def norm(x):
    return ''.join(unicodedata.normalize('NFKC',c) if unicodedata.east_asian_width(c) in ('F','H') else c for c in x).strip()

def grade(q,r):
    def bad(reason):
        return dict(id=q['id'],prediction=None,score=None,loss_reason=reason)
    if r is None:
        return bad('not_attempted')
    status=r['status']
    if status in ('transport_error','api_error','timeout','invalid_response','request_failed'):
        return bad('request_failed')
    if status!='ok':
        if r.get('reason') in ('empty_response','empty_content','empty_marked_answer') or status=='missing_prediction':
            return bad('missing_prediction')
        return bad('invalid_format' if str(r.get('reason','')).startswith('invalid_') else 'parse_error')
    k,g,p=q['question_type'],q['answers'],r.get('answer')
    if isinstance(p,str):
        p=re.split('[;；]',p) if k==F else [p]
    if not p:
        return bad('missing_prediction')
    if not isinstance(p,list) or not all(isinstance(x,str) and x.strip() for x in p):
        return bad('invalid_format')
    p=[x.strip() for x in p]
    reason='incorrect'
    if k==F:
        ok=list(map(norm,p))==list(map(norm,g))
    else:
        if not set(p)<=set(q['choices']) or (k==S and len(p)!=1):
            return bad('invalid_format')
        p=sorted(set(p))
        ok=set(p)==set(g)
        if k==M:
            reason='missing_options' if set(p)<set(g) else 'extra_options' if set(p)>set(g) else 'missing_and_extra_options'
    return dict(id=q['id'],prediction=p,score=int(ok),loss_reason=None if ok else reason)

def ratio(a,b):
    return round(a/b,6) if b else None

def summary(qs,preds):
    def stat(rows):
        n=len(rows)
        valid=sum(p['score'] is not None for p in rows)
        right=sum(p['score']==1 for p in rows)
        return dict(expected=n,attempted=n-sum(p['loss_reason']=='not_attempted' for p in rows),
                    valid=valid,correct=right,incorrect=valid-right,anomalies=n-valid,
                    accuracy=ratio(right,valid),coverage=ratio(valid,n),anomaly_rate=ratio(n-valid,n))
    result=stat(preds)
    for field,key in [('question_type','type'),('school_stage','school_stage'),('subject','subject')]:
        groups=defaultdict(list)
        for q,p in zip(qs,preds,strict=True):
            require(p['id']==q['id'],'id mismatch')
            groups[q[field]].append(p)
        result['by_'+key]={g:stat(groups[g]) for g in (TYPES if key=='type' else sorted(groups))}
    types=list(result['by_type'].values())
    result['macro_by_type']=round(sum(s['correct']/s['valid'] for s in types)/3,6) if all(s['valid'] for s in types) else None
    c=Counter(p['loss_reason'] for p in preds)
    result['anomaly_by_reason']={key:c[key] for key in FAIL}
    return result

def score(folder,split,qs):
    info=read(folder/'run_summary.json')
    model=info['model']
    require(not info.get('synthetic') and info.get('backend_type')!='mock','练习结果不可用于正式统计')
    require(info['input_sha256']==digest(blind(split)),'盲测输入摘要不匹配')
    config=read(folder/'run_config.json')
    require(config['model']==model and config['input_sha256']==info['input_sha256'] and
            config['phase']==('test' if split=='test' else 'compare') and
            config['mode'] in ('direct','brief') and config.get('revision'),'配置、模型或轮次不匹配')
    rows={}
    for line in (folder/'predictions.jsonl').read_text('utf-8-sig').splitlines():
        r=json.loads(line)
        require(r['id'] not in rows and r['model']==model,'重复 ID 或混合模型')
        rows[r['id']]=r
    require(set(rows)=={q['id'] for q in qs},'未完成整轮或混入其他题号，请先续跑')
    preds=[grade(q,rows[q['id']]) for q in qs]
    result=dict(model_id=model,model_version=config.get('revision') or model,run_id=folder.name,
                split=split,config=config,summary=summary(qs,preds),predictions=preds)
    tag=re.sub('[^A-Za-z0-9._-]','_',model)
    return f'Predictions_{tag}_{folder.name}.json',result

def member_tables(qs,runs):
    tables={i:[] for i in range(2,7)}
    ladder={}
    for run in runs:
        m,u=run['model_id'],run['run_id']
        prefix=[m,u]
        ps=run['predictions']
        ids=[p['id'] for p in ps]
        want={q['id'] for q in qs}
        require(len(set(ids))==len(ids)==len(want) and set(ids)==want,'ID 校验失败')
        a=run['summary']
        require(a==summary(qs,ps),'汇总不一致')
        by=defaultdict(Counter)
        loss=defaultdict(Counter)
        for q,p in zip(qs,ps):
            k=q['question_type']
            loss[k][p['loss_reason']]+=1
            if k==S:
                c=by[q['subject']]
                c['n']+=1
                c['v']+=int(p['score'] is not None)
                c['c']+=int(p['score']==1)
        for g,c in sorted(by.items()):
            tables[2].append(prefix+[g,c['n'],c['v'],c['c'],c['n']-c['v']])
        for no,k,keys in [(3,M,['missing_options','extra_options','missing_and_extra_options']),(4,F,FAIL)]:
            b=a['by_type'][k]
            tables[no].append(prefix+[b['valid'],b['correct']]+[loss[k][x] for x in keys]+([b['anomalies']] if k==M else []))
        tables[6].append(prefix+[len(qs),len(set(ids)),len(want-set(ids)),len(set(ids)-want),len(ids)-len(set(ids)),
                          sum(x['score']!=None for x in ps),sum(x['score']==1 for x in ps),sum(x['score']==None for x in ps),
                          a['accuracy'] if a['accuracy']!=None else 'null'])
        match=re.fullmatch(r'Qwen3\.5-(0\.8|2|4|9|27)B(?:-FP8)?',m.split('/')[-1],re.I)
        if match and run['split']=='test':
            size=match[1]
            require(size not in ladder,'同规模存在多轮，请每轮使用独立批次')
            ladder[size]=run
    if set(ladder)==set(SIZES):
        for size in SIZES:
            run=ladder[size]
            for k in TYPES:
                common=[j for j,q in enumerate(qs) if q['question_type']==k and all(r['predictions'][j]['score']!=None for r in ladder.values())]
                tables[5].append([run['model_id'],run['run_id'],size,k,len(common),
                    sum(run['predictions'][j]['score'] for j in common),run['config'].get('precision','未记录')])
    return tables


def materials(no,rows,label,out):
    card=(TEAM/'ai_guides'/f'{no:02}.md').read_text('utf8')
    prompt=card.split('~~~text' if '~~~text' in card else chr(96)*3+'text')[1].split(chr(96)*3)[0].strip()
    fields=prompt.split('所需列名\n')[1].splitlines()[0].split(',')
    require(all(len(r)==len(fields) for r in rows),'列数不匹配')
    buf=io.StringIO()
    writer=csv.writer(buf,lineterminator='\n')
    writer.writerow(fields)
    writer.writerows(rows)
    csvtext=buf.getvalue()
    version=hashlib.sha256(csvtext.encode()).hexdigest()[:12]
    prompt=re.sub('数据集 .*?\n范围 .*?\n数据版本 .*?\n',f'批次 {label}\n数据版本 {version}\n',prompt)
    prompt=prompt.replace('[粘贴到这里]',csvtext)
    check=card.split('## 交给搭档的检查项')[1].split('##')[0].strip()
    title=f'{no:02} · {NAMES[no-1]}'
    report=f'# {title}\n\n{label} ｜ 汇总表指纹 {version}\n\n## 本人操作\n\n[填写实际环境、检查步骤和范围]\n\n## 复算一项\n\n[原始行、分子、分母、计算结果及与程序的对照]\n\n## 观察与限制\n\n[引用具体数字，说明可以得出的结论和局限]\n\n## 工具使用\n\n[实际使用的程序、AI 辅助部分和个人修订]\n\n## 交叉审核\n\n{check}\n\n[填写实际 PR 链接和处理结果]\n'
    stem=f'{no:02}_{NAMES[no-1]}'
    payload=dict(no=no,title=title,label=label,version=version,check=check,report=report,fields=fields,
                 rows=rows,csv=csvtext,prompt=prompt)
    html=(TEAM/'page.template').read_text('utf8').replace('DATA_HERE',js(payload).replace('<',r'\u003c'))
    save(out/f'{stem}.html',html)
    save(out/'配套文件'/f'{stem}.csv','\ufeff'+csvtext)
    save(out/'配套文件'/f'{stem}_报告.md',report)

def practice():
    tables={1:[['练习','初中','数学',k,n] for k,n in zip(TYPES,[80,12,8])],
            2:[['demo','practice','数学',50,48,40,2],['demo','practice','历史',30,30,20,0]],
            3:[['demo','practice',20,12,4,3,1,2]],
            4:[['demo','practice',16,9,1,0,1,1,1]],
            5:[[f'demo-{s}','practice',s,k,20,8+i+j,'模拟'] for i,s in enumerate(SIZES) for j,k in enumerate(TYPES)],
            6:[['demo','practice',50,50,0,0,0,48,36,2,0.75]]}
    for no,rows in tables.items():
        materials(no,rows,'练习 · 各卡独立虚构数据，禁止用于正式成绩',TEAM/'练习')

def main():
    practice()
    counts=prepare()
    out=TEAM/'发给组员'
    materials(1,counts,'真实数据 · train / dev / test 全量分布',out/'01_数据集')
    for split in ['dev200','dev','test']:
        (PRIVATE/'inbox'/split).mkdir(parents=True,exist_ok=True)
    print('已核对 21000 道题，生成盲测文件、六份练习和 01 真实统计。')
    if len(sys.argv)<2:
        return
    split=sys.argv[1]
    require(split in ('dev200','dev','test'),'split')
    qs=read(source('test' if split=='test' else 'dev'))
    if split=='dev200':
        byid={q['id']:q for q in qs}
        qs=[byid[json.loads(l)['id']] for l in blind(split).read_text('utf8').splitlines()]
    runs=[]
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    dest=PRIVATE/'scored'/split/stamp
    for folder in sorted((PRIVATE/'inbox'/split).iterdir()):
        if folder.is_dir():
            name,res=score(folder,split,qs)
            save(dest/name,js(res))
            res['seconds']=read(folder/'run_summary.json').get('seconds')
            runs.append(res)
    require(runs,'未发现完整运行目录，请先放入结果文件夹')
    if split=='test':
        require(len({r['config']['mode'] for r in runs})==1,'正式测试不能混合提示词')
        require(len({r['model_id'] for r in runs})==len(runs),'每模型仅留一个正式轮次')
    tables=member_tables(qs,runs)
    common=[i for i in range(len(qs)) if all(r['predictions'][i]['score']!=None for r in runs)]
    cmp=[]
    for r in runs:
        s=summary([qs[i] for i in common],[r['predictions'][i] for i in common])
        cmp.append(dict(model_id=r['model_id'],run_id=r['run_id'],missing=len(qs)-r['summary']['valid'],common=s))
    save(dest/'common.json',js(cmp))
    from course_verify import verify
    for path in dest.glob('Predictions_*.json'):
        verify(qs, read(path))
    for no,rows in tables.items():
        if rows:
            materials(no,rows,f'{split} · 每轮 {len(qs)} 题 · {len(runs)} 轮 · {stamp}',out/split/stamp)
        else:
            print('05 等待五档模型到齐。')
    lines=['model_id,run_id,mode,valid,correct,coverage,macro_by_type,accuracy,seconds']
    for r in runs:
        a=r['summary']
        sec=read(PRIVATE/'inbox'/split/r['run_id']/'run_summary.json').get('seconds','')
        lines.append(','.join(map(str,[r['model_id'],r['run_id'],r['config']['mode'],a['valid'],a['correct'],a['coverage'],a['macro_by_type'],a['accuracy'],sec])))
    save(dest/'overview.csv','\ufeff'+'\n'.join(lines))
    if split=='test':
        from late_team import after_test
        after_test(qs,runs,TEAM/'组员任务包'/'正式'/stamp)
    print('\n'.join(lines))
    print(dest, len(runs),'轮，所有轮共同有效',len(common))

if __name__=='__main__':
    main()
