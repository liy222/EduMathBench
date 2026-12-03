"""Run the v0.4 formal campaign with a common 16,384-token output limit."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import time

import eval_batch as batch
import eval_engine as engine
from eval_credentials import load_project_env
import formal_eval_v04 as previous
from formal_report_v04 import report

ROOT = previous.ROOT
CONFIG = ROOT / 'config/formal_v04_16384'
RUNS = ROOT / 'runs/formal_v04_16384'
MAX_OUTPUT = 16384
MAX_REQUESTS = 11500
CAP = {'test_main': 1720, 'test_on': 315}
STATUS = 'skipped_by_user_after_output_limit_change'
KIMI = 'kimi-k3'
QWEN = 'qwen3.8-flash'
QWEN_SUPPLEMENT = tuple(f'EMB-V-WEB2R2-G9-{i}' for i in (290, 292, 294, 295, 296, 298, 299))
LOW_AMENDMENT = 'low_thinking_amendment.json'


def prepare():
    old = previous.verify_lock()
    require = previous.require
    archived = {}
    for version in ('formal_v04', 'formal_v04_v2'):
        path = ROOT / 'runs' / version
        gate_path = path / 'precheck_gate.json'
        gate = engine.read_json(gate_path)
        require(not (path / 'formal_launch.json').exists() and not gate['formal_requests_sent'],
                'Earlier formal execution exists; stop to reconcile budgets')
        archived[version] = {'requests': gate['requests'], 'passed': gate['passed'],
                             'path': previous.local_path(gate_path), 'sha256': engine.file_sha256(gate_path)}
    artifacts = []

    def save(path, value):
        previous.write_once(path, value)
        artifacts.append(path)

    for name in ('test300.json', 'pricing_reference.json'):
        save(CONFIG / name, engine.read_json(previous.CONFIG / name))
    allocations = {}
    for stage, cap in CAP.items():
        manifest = copy.deepcopy(engine.read_json(previous.CONFIG / f'{stage}.json'))
        for entry in manifest['models']:
            cfg = engine.read_json(ROOT / entry['config'])
            cfg['backend']['max_output_tokens'] = MAX_OUTPUT
            cfg['max_requests'] = cap
            if 'selection' in cfg:
                p = CONFIG / 'test300.json'
                require(engine.file_sha256(p) == cfg['selection']['sha256'], 'Sample identity changed')
                cfg['selection']['path'] = previous.local_path(p)
            path = CONFIG / stage / f"{entry['output_name']}.json"
            save(path, cfg)
            entry['config'] = previous.local_path(path)
        allocations[stage] = len(manifest['models']) * cap
        manifest.update(version=f'formal-v04-{stage}-16384', max_requests_total=allocations[stage])
        save(CONFIG / f'{stage}.json', manifest)
    prior_count = sum(r['requests'] for r in archived.values())
    require(prior_count + sum(allocations.values()) <= MAX_REQUESTS, 'Campaign request ceiling exceeded')
    frozen = {**old, 'version': 'formal-v04-v2-16384', 'max_output_tokens': MAX_OUTPUT,
              'precheck_status': STATUS, 'archived_prechecks': archived,
              'nominal_requests': {'new_precheck': 0, 'formal': 10800},
              'formal_allocations': allocations, 'prior_requests': prior_count,
              'allocated_request_caps': prior_count + sum(allocations.values()),
              'formal_execution': 'User directed continuation without repeating 108-item precheck.',
              'files': {previous.local_path(p): engine.file_sha256(p) for p in artifacts}}
    previous.write_once(CONFIG / 'protocol.json', frozen)
    return frozen


def verify():
    lock = engine.read_json(CONFIG / 'protocol.json')
    previous.require(lock == prepare(), 'Frozen formal configuration differs')
    return lock


def low_contrast_files():
    manifest = engine.read_json(CONFIG / 'test_on.json')
    manifest['version'] += '-all-low'
    model_path = CONFIG / 'amendments' / 'qwen3.8-flash-low.json'
    target = next(e for e in manifest['models'] if e['output_name'] == QWEN)
    cfg = engine.read_json(ROOT / target['config'])
    cfg['backend']['request_extra']['reasoning_effort'] = 'low'
    target['config'] = previous.local_path(model_path)
    for model in manifest['models']:
        config = cfg if model is target else engine.read_json(ROOT / model['config'])
        previous.require(config['backend']['request_extra']['reasoning_effort'] == 'low', 'Contrast requires explicit low reasoning')
    return {model_path: cfg, CONFIG / 'amendments' / 'test_on_low.json': manifest}


def low_amendment(files):
    return {'source_protocol_sha256': engine.file_sha256(CONFIG / 'protocol.json'),
            'stage': 'test_on', 'reason': 'User requested low or medium; all three thinking conditions use low',
            'only_request_change': 'Qwen enable_thinking=true now additionally sets reasoning_effort=low',
            'files': {previous.local_path(p): engine.file_sha256(p) for p in files}}


def prepare_low():
    with engine.run_lock(RUNS / 'controller'):
        verify()
        previous.require(not (RUNS / 'test_on' / 'batch.json').exists(), 'Contrast stage already started')
        files = low_contrast_files()
        for path, value in files.items():
            previous.write_once(path, value)
        amendment = low_amendment(files)
        previous.write_once(CONFIG / 'amendments' / LOW_AMENDMENT, amendment)
        return amendment


def stage_manifest(stage):
    path = CONFIG / 'amendments' / LOW_AMENDMENT
    if stage != 'test_on' or not path.exists():
        return CONFIG / f'{stage}.json'
    files = low_contrast_files()
    previous.require(all(engine.read_json(p) == cfg for p, cfg in files.items())
                     and engine.read_json(path) == low_amendment(files), 'Low-thinking amendment changed')
    return CONFIG / 'amendments' / 'test_on_low.json'


def check():
    lock = verify()
    load_project_env()
    result = {'external_requests': 0, 'protocol': lock['version'], 'stages': {}}
    for stage in CAP:
        manifest = stage_manifest(stage)
        stopped = (KIMI,) if stage == 'test_main' and engine.user_stop_record(RUNS / stage / KIMI) else ()
        readiness, plan = batch._load_plan(manifest, allow_test=True, project_root=ROOT, stopped_names=stopped)
        result['stages'][stage] = {'ready': readiness['ready_for_api'], 'issues': readiness['issues'],
                                   'models': len(plan), 'allocated': readiness.get('allocated_request_limit')}
        for r in plan:
            cfg = r['config']
            meta = r['report'].get('dataset', {})
            previous.require(cfg['backend']['max_output_tokens'] == MAX_OUTPUT and cfg.get('prompt_version') == previous.PROMPT,
                             'Unexpected prompt or output budget')
            target = 1650 if stage == 'test_main' else 300
            previous.require(meta.get('selected_count', meta.get('input_count')) == target, 'Wrong formal item count')
    result['ready'] = all(s['ready'] for s in result['stages'].values())
    engine.write_json(RUNS / 'local_readiness.json', result)
    return result


def stop_kimi():
    """Record a user decision against the inactive worker without changing its results."""
    verify()
    folder = RUNS / 'test_main' / KIMI
    with engine.run_lock(folder):
        previous_stop = engine.user_stop_record(folder)
        if previous_stop is not None:
            return previous_stop
        path = folder / 'run.json'
        run = engine.read_json(path)
        previous.require(run['state'] == 'provider_paused' and run['config']['backend']['model'] == KIMI,
                         'Only the inactive Kimi worker may be stopped through this entry point')
        predictions = folder / 'predictions.jsonl'
        records = engine.read_jsonl(predictions)
        require_unique = len({r['id'] for r in records}) == len(records)
        previous.require(require_unique and all(r.get('run_id') == run['run_id'] for r in records),
                         'The Kimi archive does not match its run')
        stop = {'state': 'user_stopped', 'model': KIMI, 'reason': 'user_stopped_due_to_cost',
                'decided_at': engine.utc_now(), 'run_id': run['run_id'],
                'recorded_questions': len(records), 'valid_answers': sum(r.get('status') == 'ok' for r in records),
                'request_count': len(run['remote_attempts']), 'eligible_for_full_test_ranking': False,
                'run_sha256': engine.file_sha256(path), 'predictions_sha256': engine.file_sha256(predictions)}
        previous.write_once(folder / 'user_stop.json', stop)
        return stop


def wait_for_controller():
    """Hand off after the current controller finishes its already running workers."""
    lock = RUNS / 'controller' / '.run.lock'
    while lock.is_file():
        time.sleep(10)


def supplement_qwen(approved_total):
    previous.require(approved_total == MAX_REQUESTS, 'Use the campaign ceiling of 11500 total requests')
    with engine.run_lock(RUNS / 'controller'):
        lock = verify()
        launch = engine.read_json(RUNS / 'formal_launch.json')
        previous.require(launch['approved_total'] == approved_total
                         and launch['protocol_sha256'] == engine.file_sha256(CONFIG / 'protocol.json'),
                         'Formal launch authorization mismatch')
        previous.require(lock['allocated_request_caps'] + len(QWEN_SUPPLEMENT) <= approved_total,
                         'Supplement would exceed the campaign request ceiling')
        selection = engine.read_json(CONFIG / 'test300.json')
        previous.require(not set(selection['ids']).intersection(QWEN_SUPPLEMENT), 'Supplement must not alter the contrast cohort')
        load_project_env()
        config = engine.read_json(CONFIG / 'test_main' / f'{QWEN}.json')
        folder = RUNS / 'test_main' / QWEN
        return engine.execute_run(config, folder, resume=True, allow_test=True, formal_release=True,
                                  budget_supplement=QWEN_SUPPLEMENT)


def run(approved_total, resume):
    previous.require(approved_total == MAX_REQUESTS, 'Use the campaign ceiling of 11500 total requests')
    with engine.run_lock(RUNS / 'controller'):
        lock = verify()
        previous.require(check()['ready'], 'Local prerequisite checks failed')
        previous.write_once(RUNS / 'formal_launch.json', {
            'approved_total': approved_total, 'prior_requests': lock['prior_requests'],
            'formal_request_cap': sum(lock['formal_allocations'].values()),
            'protocol_sha256': engine.file_sha256(CONFIG / 'protocol.json'),
            'pricing_sha256': engine.file_sha256(CONFIG / 'pricing_reference.json'),
            'precheck_status': STATUS,
        })
        for stage in CAP:
            path = RUNS / stage
            result = batch.run_batch(stage_manifest(stage), path, project_root=ROOT,
                                     resume=resume and (path / 'batch.json').exists(), allow_test=True, formal_release=True)
            target = 1650 if stage == 'test_main' else 300
            active = [x for x in result.get('models', []) if x['state'] != 'user_stopped']
            complete = result.get('state') in {'complete', 'complete_with_issues'} and all(
                x.get('overall', {}).get('attempted') == target for x in active) and bool(active)
            if not complete:
                if stage == 'test_on':
                    make_report()
                raise engine.EvaluationError(f'{stage} incomplete; inspect batch_summary.json and resume after addressing the blocker')
        return make_report()


def make_report():
    return report(config_dir=CONFIG, run_dir=RUNS, verify_protocol=verify, contrast_manifest=stage_manifest('test_on'))


def main():
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'check', 'run', 'report', 'stop-kimi', 'supplement-qwen', 'prepare-low', 'continue-low'))
    parser.add_argument('--approved-total', type=int)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--wait-for-controller', action='store_true')
    args = parser.parse_args()
    if args.action in {'run', 'supplement-qwen', 'continue-low'}:
        if args.approved_total != MAX_REQUESTS:
            parser.error('run requires --approved-total 11500')
        if args.wait_for_controller:
            if not args.resume or not engine.user_stop_record(RUNS / 'test_main' / KIMI):
                parser.error('--wait-for-controller requires a resume with a recorded Kimi stop')
            wait_for_controller()
        if args.action == 'continue-low':
            previous.require(stage_manifest('test_on').name == 'test_on_low.json', 'Prepare the all-low amendment first')
            supplemental_result = supplement_qwen(args.approved_total)
            previous.require(not supplemental_result['budget_unrun_count'], 'Supplement incomplete; contrast was not started')
            result = run(args.approved_total, resume=True)
        else:
            result = (run(args.approved_total, args.resume) if args.action == 'run'
                      else supplement_qwen(args.approved_total))
    else:
        result = {'prepare': prepare, 'check': check, 'report': make_report, 'stop-kimi': stop_kimi, 'prepare-low': prepare_low}[args.action]()
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get('ready') is False or result.get('complete') is False)


if __name__ == '__main__':
    raise SystemExit(main())
