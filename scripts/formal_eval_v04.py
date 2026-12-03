"""Prepare, precheck, and explicitly release the EduMathBench v0.4 campaign."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path

import eval_batch as batch
import eval_engine as engine
from eval_credentials import load_project_env

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/benchmark_web_v0.4_text'
V1_CONFIG = ROOT / 'config/formal_v04'
CONFIG = ROOT / 'config/formal_v04_v2'
RUNS = ROOT / 'runs/formal_v04_v2'
PROMPT = 'emb-choice-v2'
SEED = '20261119'
PAIRED = {'deepseek-flash', 'qwen3.8-flash', 'doubao-seed-2.1-lite'}
STAGES = {'precheck_main': (6, 'dev', 12, 18), 'precheck_on': (3, 'dev', 12, 18),
          'test_main': (6, 'test', 1650, 1730), 'test_on': (3, 'test', 300, 315)}
PAIR_ID_SHA256 = '71ef508204bab98021b4320102f514688ada1134a832c0487af84e95f293d4f8'
MAX_TOTAL = 11500
PRECHECK_CAP = 162


def require(condition, message):
    if not condition:
        raise engine.EvaluationError(message)


def key(row):
    identifier = row['id']
    return hashlib.sha256(f'{SEED}|{identifier}'.encode()).hexdigest(), identifier


def flags(row):
    return bool(row['image_assets']), row['difficulty'] == '困难'


def allocate(rows, group, n):
    """Largest remainder allocation; tie-break by group then by seeded ID."""
    require(0 <= n <= len(rows), 'Insufficient rows for a frozen quota')
    if n == 0:
        return []
    bins = defaultdict(list)
    for row in rows:
        bins[group(row)].append(row)
    expected = {k: Fraction(n * len(v), len(rows)) for k, v in bins.items()}
    quotas = {k: int(v) for k, v in expected.items()}
    remainders = sorted(bins, key=lambda k: (-(expected[k] - quotas[k]), k))
    for k in remainders[:n - sum(quotas.values())]:
        quotas[k] += 1
    return [row for k in sorted(bins) for row in sorted(bins[k], key=key)[:quotas[k]]]


def paired_selection(rows):
    by_id = {r['id']: r for r in rows}
    variants = [r for r in rows if r['kind'] == 'variant']
    families = {r['family_id'] for r in variants}
    require(len(rows) == len(by_id) == 1650 and len(variants) == 300, 'Wrong test population')
    require(all(v['parent_id'] in by_id and by_id[v['parent_id']]['kind'] == 'public'
                and by_id[v['parent_id']]['family_id'] == v['family_id']
                and by_id[v['parent_id']]['grade'] == v['grade'] for v in variants), 'Incomplete test families')
    chosen = []
    for grade in (7, 8, 9):
        vp = allocate([r for r in variants if r['grade'] == grade], lambda r: (r['difficulty'], r['module']), 30)
        duo = [r for v in vp for r in (by_id[v['parent_id']], v)]
        images = 20 - sum(flags(r)[0] for r in duo)
        hard = max(0, 25 - sum(flags(r)[1] for r in duo))
        by_family = {}
        for r in sorted(rows, key=key):
            if r['grade'] == grade and r['kind'] == 'public' and r['family_id'] not in families:
                by_family.setdefault(r['family_id'], r)
        bins = defaultdict(list)
        for r in by_family.values():
            bins[flags(r)].append(r)
        feasible = []
        for both in range(41):
            n = {(True, True): both, (True, False): images - both,
                 (False, True): hard - both, (False, False): 40 - images - hard + both}
            if all(0 <= a <= len(bins[k]) for k, a in n.items()):
                distance = sum(abs(a - Fraction(40 * len(bins[k]), len(by_family))) for k, a in n.items())
                feasible.append((distance, both, n))
        require(feasible, f'No valid standalone quota for grade {grade}')
        _, _, quotas = min(feasible)
        selected = duo + [r for k, n in sorted(quotas.items())
                          for r in allocate(bins[k], lambda r: (r['module'], r['difficulty']), n)]
        require(len(selected) == 100 and sum(flags(r)[0] for r in selected) == 20, 'Sample quota drift')
        chosen.extend(selected)
    identifiers = sorted(r['id'] for r in chosen)
    id_hash = hashlib.sha256(('\n'.join(identifiers) + '\n').encode()).hexdigest()
    require(len(set(identifiers)) == 300 and len({r['family_id'] for r in chosen}) == 210
            and id_hash == PAIR_ID_SHA256, 'Frozen 300-item sample changed')
    return chosen


def dev_selection(rows):
    def priority(r):
        option_image = any(a['field'].startswith('option_') for a in r['image_assets'])
        return not option_image, not flags(r)[1], key(r)
    chosen = []
    for grade, image_count in ((7, 2), (8, 1), (9, 3)):
        for image, size in ((True, image_count), (False, 4 - image_count)):
            pool = [r for r in rows if r['grade'] == grade and flags(r)[0] == image]
            require(len(pool) >= size, 'Invalid dev image quota')
            chosen.extend(sorted(pool, key=priority)[:size])
    return chosen


def local_path(path):
    return path.relative_to(ROOT).as_posix()


def write_once(path, value):
    if path.exists():
        require(engine.read_json(path) == value, f'Frozen output differs: {local_path(path)}')
    else:
        engine.write_json(path, value)


def cohort(path, rows, info):
    write_once(path, {'split': info['split'], 'input_sha256': info['input_sha256'],
                      'seed': SEED, 'ids': sorted(r['id'] for r in rows)})
    return {'path': local_path(path), 'sha256': engine.file_sha256(path)}


def prepare():
    write_once(CONFIG / 'pricing_reference.json', engine.read_json(V1_CONFIG / 'pricing_reference.json'))
    dev, dev_info = engine.load_dataset(DATA, 'dev')
    test, test_info = engine.load_dataset(DATA, 'test')
    p = paired_selection(test)
    d = dev_selection(dev)
    dev_cohort = cohort(CONFIG / 'dev12.json', d, dev_info)
    pair_cohort = cohort(CONFIG / 'test300.json', p, test_info)
    template = engine.read_json(ROOT / 'config/evaluation_dev150_1000.json')
    artifacts = [Path(dev_cohort['path']), Path(pair_cohort['path'])]
    for stage, (_, split, n, cap) in STAGES.items():
        entries = []
        for entry in template['models']:
            name = entry['output_name']
            if stage.endswith('_on') and name not in PAIRED:
                continue
            old = engine.read_json(ROOT / entry['config'])
            backend = copy.deepcopy(old['backend'])
            backend.update(max_output_tokens=8192, max_retries=1)
            mode = old['parameter_mode']
            if name == 'qwen3.8-flash':
                backend['temperature'] = 0.6
            if stage.endswith('_on'):
                mode = 'explicit_thinking_on'
                if name == 'qwen3.8-flash':
                    backend['request_extra'] = {'enable_thinking': True}
                else:
                    backend['request_extra'] = {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low'}
                    if name == 'deepseek-flash':
                        backend['temperature'] = None  # Ignored by the provider in thinking mode.
            config = {'backend': backend, 'data_root': local_path(DATA), 'split': split,
                      'max_requests': cap, 'max_total_tokens': None, 'parameter_mode': mode,
                      'pause_on_provider_error': True, 'formal_release_required': split == 'test',
                      'prompt_version': PROMPT,
                      'protocol_note': 'v0.4 fixed inputs; gold answers read only during scoring.'}
            if split == 'dev':
                config['selection'] = dev_cohort
            elif stage == 'test_on':
                config['selection'] = pair_cohort
            else:
                # Run the shared 300 early in each baseline, in the same order as its ON arm.
                config['priority_ids'] = sorted(r['id'] for r in p)
            model_file = CONFIG / stage / f'{name}.json'
            write_once(model_file, config)
            artifacts.append(model_file)
            entries.append({**entry, 'config': local_path(model_file)})
        file = CONFIG / f'{stage}.json'
        write_once(file, {'version': f'formal-v04-{stage}-v2', 'stage': f'v04_{stage}', 'split': split,
                           'parallel_workers': 3, 'expected_selected_count': n,
                           'expected_data_manifest_sha256': test_info['manifest_sha256'],
                           'max_requests_total': len(entries) * cap, 'models': entries})
        artifacts.append(file)
    data = engine.read_json(DATA / 'manifest.json')
    require(engine.file_sha256(DATA / 'questions.jsonl') == data['questions_sha256'], 'Question metadata drift')
    for split in ('dev', 'test'):
        entry = data['answers'][split]
        # Integrity only; no answers are parsed during preparation or readiness.
        require(engine.file_sha256(engine.contained_path(DATA, entry['path'])) == entry['sha256'], 'Answer checksum mismatch')
    prompt = engine.prompt_spec({'prompt_version': PROMPT})
    frozen = {'version': 'formal-v04-v2', 'data_manifest_sha256': test_info['manifest_sha256'],
              'questions_sha256': data['questions_sha256'], 'answers': data['answers'],
              'files': {local_path((ROOT / f).resolve()): engine.file_sha256(ROOT / f) for f in artifacts},
              'prompt': prompt['version'], 'system_prompt': prompt['system_prompt'], 'prompt_sha256': engine.digest(prompt),
              'test_population': test_info['input_count'], 'images_in_test': sum(flags(r)[0] for r in test),
              'sample': {'size': len(p), 'images': sum(flags(r)[0] for r in p), 'hard': sum(flags(r)[1] for r in p),
                         'complete_pairs': sum(r['kind'] == 'variant' for r in p), 'grade_counts': dict(Counter(str(r['grade']) for r in p))},
              'nominal_requests': {'precheck': 108, 'formal': 10800}, 'allocated_request_caps': 11487,
              'recommended_cap': MAX_TOTAL, 'formal_execution': 'requires precheck gate and separate user authorization'}
    write_once(CONFIG / 'protocol.json', frozen)
    return frozen


def verify_lock():
    lock = engine.read_json(CONFIG / 'protocol.json')
    require(lock == prepare(), 'Prepared protocol drifted')
    for file, expected in lock['files'].items():
        actual = engine.file_sha256(engine.contained_path(ROOT, file))
        require(actual == expected, f'Frozen file changed: {file}')
    return lock


def check(stages=None):
    verify_lock()
    load_project_env()
    stages = stages or list(STAGES)
    reports = {}
    verified_images = set()
    for stage in stages:
        _, split, n, _ = STAGES[stage]
        path = CONFIG / f'{stage}.json'
        Readiness, plan = batch._load_plan(path, allow_test=split == 'test', project_root=ROOT)
        reports[stage] = Readiness
        for run in plan:
            cfg = run['config']
            b = cfg['backend']
            rows, info = engine.load_dataset(DATA, split)
            rows, _ = engine.select_items(rows, cfg, info)
            require(len(rows) == n, f'{stage} input count changed')
            k = (split, b['supports_images'], b.get('minimum_image_dimension', 0))
            if k not in verified_images:
                # Also verify all images in the split for this adapter policy.
                for row in engine.load_dataset(DATA, split)[0]:
                    if row['image_assets']:
                        _, skip, error = engine.image_content(row, DATA, k[1], minimum_dimension=k[2])
                        require(not skip, f'{stage}: image {row["id"]}: {error}')
                verified_images.add(k)
    result = {'ready': all(r['ready_for_api'] for r in reports.values()), 'external_requests': 0,
              'verified_image_policy_count': len(verified_images),
              'stages': {k: {'models': len(v['models']), 'issues': v['issues'],
                             'allocated_cap': v.get('allocated_request_limit')} for k, v in reports.items()}}
    engine.write_json(RUNS / 'local_readiness.json', result)
    return result


def run_stage(stage, resume=False):
    target = RUNS / stage
    return batch.run_batch(CONFIG / f'{stage}.json', target, project_root=ROOT,
                           resume=resume and (target / 'batch.json').exists(),
                           allow_test=stage.startswith('test_'), formal_release=stage.startswith('test_'))


def final_response(detail):
    attempts = detail.get('attempts', [])
    response = attempts[-1].get('raw_response') if attempts else None
    if not isinstance(response, dict):
        return {}, {}, {}
    choices = response.get('choices')
    first = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    msg = first.get('message')
    return response, first, msg if isinstance(msg, dict) else {}


def has_reasoning(response, message):
    usage = response.get('usage') or {}
    details = usage.get('completion_tokens_details') if isinstance(usage, dict) else None
    tokens = details.get('reasoning_tokens') if isinstance(details, dict) else None
    return (isinstance(tokens, int) and tokens > 0) or bool(message.get('reasoning_content') or message.get('reasoning'))


def tally_precheck():
    from formal_report_v04 import usage_summary
    cases = []
    for stage in ('precheck_main', 'precheck_on'):
        manifest = engine.read_json(CONFIG / f'{stage}.json')
        for entry in manifest['models']:
            name = entry['output_name']
            folder = RUNS / stage / name
            files = sorted((folder / 'items').glob('*.json'))
            rows = [engine.read_json(p) for p in files]
            complete = [r for r in rows if r.get('complete') and r.get('attempted')]
            calls = engine.budget_usage(engine.read_json(folder / 'run.json')) if (folder / 'run.json').exists() else {}
            responses = [final_response(r) for r in complete]
            accepted = sum(bool(r[1]) for r in responses)
            parsed = sum(r['status'] == 'ok' for r in complete)
            reasoned = sum(has_reasoning(r, m) for r, _, m in responses)
            truncation = sum(c.get('finish_reason') == 'length' for _, c, _ in responses)
            actual_models = sorted({r.get('model') for r, _, _ in responses if isinstance(r.get('model'), str)})
            expected_config = engine.normalize_config(engine.read_json(ROOT / entry['config']))
            saved = engine.read_json(folder / 'run.json') if (folder / 'run.json').is_file() else {}
            if saved:
                score = engine.score_run(folder)
                expected_ids = engine.read_json(CONFIG / 'dev12.json')['ids']
                require(saved['identity']['config_sha256'] == engine.digest(expected_config), 'Precheck uses a different configuration')
                require(all(r['id'] in expected_ids and not r.get('synthetic') for r in complete), 'Invalid precheck records')
                require(score['overall']['attempted'] == len(complete), 'Precheck journal and detail disagree')
            else:
                require(not rows, 'Precheck records have no run identity')
            if stage == 'precheck_on':
                switch = reasoned > 0
            elif name in PAIRED:
                switch = reasoned == 0
            else:
                switch = True
            passed = len(complete) == accepted == 12 and parsed >= 11 and truncation == 0 and switch and len(actual_models) <= 1
            cases.append({'stage': stage, 'model': name, 'provider_models_seen': actual_models,
                          'complete': len(complete), 'http_accepted': accepted, 'parsed': parsed,
                          'responses_with_reasoning': reasoned, 'truncation': truncation,
                          'http_statuses': dict(Counter(str(a.get('http_status', 'no_response')) for r in rows for a in r.get('attempts', []))),
                          'requests': calls.get('remote_request_count', 0), 'usage': usage_summary(complete),
                          'passed': passed})
    issues = []
    for name in sorted(PAIRED):
        m = [c for c in cases if c['model'] == name]
        if all(c['provider_models_seen'] for c in m) and m[0]['provider_models_seen'] != m[1]['provider_models_seen']:
            issues.append({'model': name, 'error': 'provider returned different model IDs across modes'})
        if all(c['passed'] for c in m):
            from formal_report_v04 import matching_requests
            files = [RUNS / c['stage'] / name / 'items' for c in m]
            for identifier in engine.read_json(CONFIG / 'dev12.json')['ids']:
                pair = [engine.read_json(p / engine.item_filename(identifier))['raw_request'] for p in files]
                if not matching_requests(name, *pair):
                    issues.append({'model': name, 'error': 'mode test used different question or non-mode parameters'})
                    break
    return {'passed': not issues and all(c['passed'] for c in cases), 'issues': issues,
            'requests': sum(c['requests'] for c in cases), 'conditions': cases,
            'formal_requests_sent': 0, 'checked_at': engine.utc_now()}


def precheck(resume=False):
    require(check(['precheck_main', 'precheck_on'])['ready'], 'Development precheck local requirements failed')
    for stage in ('precheck_main', 'precheck_on'):
        run_stage(stage, resume)
    report = tally_precheck()
    engine.write_json(RUNS / 'precheck_gate.json', report)
    return report


def release(approved_total, resume=False):
    frozen = verify_lock()
    require(frozen['allocated_request_caps'] <= approved_total <= MAX_TOTAL,
            'A separate approved total between 11487 and 11500 is required for these frozen per-run caps')
    require((RUNS / 'precheck_gate.json').is_file() and engine.read_json(RUNS / 'precheck_gate.json')['passed'], 'No passed precheck gate exists')
    require(tally_precheck()['passed'], 'Precheck records did not pass revalidation')
    require((RUNS / 'budget_projection.json').is_file(), 'Prepare the budget projection before formal release')
    projection = engine.read_json(RUNS / 'budget_projection.json')
    require(projection['all_conditions_projected'] and projection['gate_passed']
            and projection['pricing_sha256'] == engine.file_sha256(CONFIG / 'pricing_reference.json')
            and projection['protocol_sha256'] == engine.file_sha256(CONFIG / 'protocol.json'),
            'Recompute the complete projection from the passed precheck and frozen prices')
    require(check(['test_main', 'test_on'])['ready'], 'Formal local requirements failed')
    write_once(RUNS / 'formal_launch.json', {'approved_total': approved_total,
               'protocol_sha256': engine.file_sha256(CONFIG / 'protocol.json'),
               'pricing_sha256': engine.file_sha256(CONFIG / 'pricing_reference.json')})
    main = run_stage('test_main', resume)
    require(main.get('state') in {'complete', 'complete_with_issues'} and all(
        r.get('overall', {}).get('attempted') == 1650 for r in main['models']), 'Main batch is incomplete; contrast batch remains locked')
    run_stage('test_on', resume)
    from formal_report_v04 import report
    result = report()
    return {'complete': result['complete'], 'out': str(RUNS / 'reports')}


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'check', 'precheck', 'estimate', 'run', 'report'])
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--approved-precheck-total', type=int)
    parser.add_argument('--approved-total', type=int)
    args = parser.parse_args()
    if args.action == 'run' and args.approved_total is None:
        parser.error('run requires separately authorized --approved-total')
    if args.action == 'precheck' and args.approved_precheck_total != PRECHECK_CAP:
        parser.error('new v2 precheck requires authorization for --approved-precheck-total 162')
    if args.action == 'prepare':
        value = prepare()
    elif args.action == 'check':
        value = check()
    elif args.action == 'precheck':
        value = precheck(args.resume)
    elif args.action == 'estimate':
        from formal_report_v04 import project_cost
        value = project_cost()
    elif args.action == 'run':
        value = release(args.approved_total, args.resume)
    else:
        from formal_report_v04 import report
        result = report()
        value = {'complete': result['complete'], 'out': str(RUNS / 'reports')}
    print(json.dumps(value, ensure_ascii=False))
    return int(value.get('ready') is False or value.get('passed') is False or (args.action == 'run' and not value['complete']))


if __name__ == '__main__':
    raise SystemExit(main())
