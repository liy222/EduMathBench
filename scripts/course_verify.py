"""Second calculation from a teacher submission and its source questions."""
import unicodedata
from collections import Counter

def verify(qs, doc):
    def check(ok, label):
        if not ok:
            raise ValueError('复算失败 '+str(label))
    def clean(text):
        return ''.join(unicodedata.normalize('NFKC',ch) if unicodedata.east_asian_width(ch) in ['H','F'] else ch for ch in text.strip()).strip()
    lookup={q['id']:q for q in qs}
    rows=doc['predictions']
    check(len(qs)==len(rows)==len(lookup) and set(lookup)=={x['id'] for x in rows},'题号')
    losses=Counter()
    for x in rows:
        q=lookup[x['id']]
        p=x['prediction']
        if p is None:
            check(x['score'] is None and x['loss_reason'] in ['missing_prediction','request_failed','parse_error','invalid_format','not_attempted'],q['id'])
            losses[x['loss_reason']]+=1
            continue
        check(isinstance(p,list) and p and all(isinstance(v,str) and v.strip() for v in p),q['id'])
        t=q['question_type']
        g=q['answers']
        reason='incorrect'
        if t=='fill_blank':
            correct=list(map(clean,p))==list(map(clean,g))
        else:
            check(all(k in q['choices'] for k in p) and (t!='single_choice' or len(p)==1),q['id'])
            missing=any(k not in p for k in g)
            extra=any(k not in g for k in p)
            correct=not (extra or missing)
            if t=='multiple_choice':
                reason='missing_and_extra_options' if missing and extra else 'missing_options' if missing else 'extra_options'
        check(x['score']==int(correct) and x['loss_reason']==(None if correct else reason),q['id'])
    def stats(data,a):
        valid=[x for x in data if x['prediction']!=None]
        c=sum(x['score'] for x in valid)
        n,v=len(data),len(valid)
        for k,val in dict(expected=n,valid=v,correct=c,incorrect=v-c,anomalies=n-v,
                          attempted=n-sum(x['loss_reason']=='not_attempted' for x in data),
                          accuracy=round(c/v,6) if v else None,coverage=round(v/n,6) if n else None,
                          anomaly_rate=round((n-v)/n,6) if n else None).items():
            check(a[k]==val,k)
        return c/v if v else None
    a=doc['summary']
    stats(rows,a)
    check(Counter(a['anomaly_by_reason'])==losses,'异常')
    for k,f in [('by_type','question_type'),('by_subject','subject'),('by_school_stage','school_stage')]:
        check({q[f] for q in qs}<=set(a[k]),k)
        scores=[stats([x for x in rows if lookup[x['id']][f]==v],s) for v,s in a[k].items()]
        if k=='by_type':
            check(len(scores)==3 and a['macro_by_type']==(None if None in scores else round(sum(scores)/3,6)),'宏平均')
