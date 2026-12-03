"""Compare answer formatting across the two v0.4 development prechecks offline."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import unicodedata

import eval_engine as engine
from formal_eval_v04 import CONFIG, DATA, ROOT, RUNS
from formal_eval_v04 import final_response


OLD = ROOT / 'runs/formal_v04'
LABEL = re.compile(r'(?:最终答案|最后答案|最终选择|final\s+answer)', re.I)
PLACEHOLDER = re.compile(r'(?:最终答案|最后答案|最终选择|final\s+answer)[*`_]*\s*[:：=]?\s*[*`_]*A\s*[-–—−~～]\s*D\b', re.I)
LAST_LINE = re.compile(r'最终答案:[A-D]')
FIELDS = ('parsed', 'repeated_label', 'literal_placeholder', 'strict_final_line')


def normalized_request(detail):
    request = detail.get('raw_request')
    if not isinstance(request, dict):
        return None
    messages = request.get('messages', [])
    if not messages or messages[0].get('role') != 'system':
        raise engine.EvaluationError('First message is not the evaluated system prompt')
    return {**request, 'messages': messages[1:]}


def markers(detail):
    text = unicodedata.normalize('NFKC', detail.get('response_text') or '').strip()
    labels = len(LABEL.findall(text))
    return {'parsed': detail.get('status') == 'ok', 'repeated_label': labels > 1,
            'literal_placeholder': bool(PLACEHOLDER.search(text)),
            'strict_final_line': labels == 1 and bool(text and LAST_LINE.fullmatch(text.splitlines()[-1]))}


def case(detail, flags, path):
    _, response, _ = final_response(detail)
    content = (detail.get('response_text') or '').strip().splitlines()
    last = content[-1] if content and LABEL.search(content[-1]) else None
    return {**flags, 'answer': detail.get('answer'), 'reason': detail.get('parse_reason'),
            'finish_reason': response.get('finish_reason'), 'last_answer_line': last[:120] if last else None,
            'detail': path.relative_to(ROOT).as_posix()}


def compare():
    gates = [engine.read_json(root / 'precheck_gate.json') for root in (OLD, RUNS)]
    conditions = [{(r['stage'], r['model']): r for r in gate['conditions']} for gate in gates]
    if conditions[0].keys() != conditions[1].keys():
        raise engine.EvaluationError('The prompt experiments do not share the same conditions')
    ids = engine.read_json(CONFIG / 'dev12.json')['ids']
    gold, _ = engine.load_answers(DATA, 'dev', set(ids))
    results, examples = [], []
    for stage, model in sorted(conditions[0]):
        totals = [Counter(), Counter()]
        shared = 0
        for identifier in ids:
            path = Path(stage) / model / 'items' / engine.item_filename(identifier)
            if not all((root / path).is_file() for root in (OLD, RUNS)):
                continue
            old, new = [engine.read_json(root / path) for root in (OLD, RUNS)]
            payloads = [normalized_request(r) for r in (old, new)]
            if any(r is None for r in payloads) or not all(r.get('attempted') and r.get('complete') for r in (old, new)):
                continue
            for detail, version in zip((old, new), ('emb-choice-v1', 'emb-choice-v2')):
                actual = detail['raw_request']['messages'][0].get('content')
                if actual != engine.prompt_spec({'prompt_version': version})['system_prompt']:
                    raise engine.EvaluationError(f'Wrong stored prompt for {model} {identifier}: {version}')
            if payloads[0] != payloads[1]:
                raise engine.EvaluationError(f'Non-prompt request changed for {model} {identifier}')
            shared += 1
            before, after = markers(old), markers(new)
            for counter, flags in zip(totals, (before, after)):
                counter.update(k for k, yes in flags.items() if yes)
            if not before['parsed'] or not after['parsed']:
                examples.append({'stage': stage, 'model': model, 'id': identifier, 'gold': gold[identifier],
                                 'before': case(old, before, OLD / path),
                                 'after': case(new, after, RUNS / path)})
        results.append({'stage': stage, 'model': model, 'matched': shared,
                        'v1': {k: totals[0][k] for k in FIELDS}, 'v2': {k: totals[1][k] for k in FIELDS}})
    totals = {side: {field: sum(r[side][field] for r in results) for field in FIELDS} for side in ('v1', 'v2')}
    report = {'scope': 'Matched development requests only; not formal model rankings.',
              'matched': sum(r['matched'] for r in results), 'totals': totals,
              'conditions': results, 'format_failure_cases': examples, 'new_requests': 0}
    engine.write_json(RUNS / 'prompt_comparison.json', report)
    return report


if __name__ == '__main__':
    result = compare()
    print(f"Compared {result['matched']} matching development responses; see prompt_comparison.json")
