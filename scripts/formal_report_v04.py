"""Offline summaries for the held-out EduMathBench v0.4 runs."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
import html
import io
from pathlib import Path
import random
import statistics

import eval_engine as engine

SEED = 20261119
USAGE_FIELDS = ('prompt_tokens', 'completion_tokens', 'reasoning_tokens', 'total_tokens')


def usage_summary(rows):
    totals = Counter()
    known = Counter()
    attempts = 0
    for row in rows:
        for attempt in row.get('attempts', []):
            attempts += 1
            response = attempt.get('raw_response')
            usage = response.get('usage') if isinstance(response, dict) else None
            if not isinstance(usage, dict):
                continue
            parts = usage.get('completion_tokens_details')
            values = {**usage, 'reasoning_tokens': parts.get('reasoning_tokens') if isinstance(parts, dict) else usage.get('reasoning_tokens')}
            for field in USAGE_FIELDS:
                value = values.get(field)
                if type(value) is int and value >= 0:
                    totals[field] += value
                    known[field] += 1
    return {'attempts_with_saved_details': attempts,
            **{f: {'sum_known': totals[f] if known[f] else None, 'known': known[f], 'unknown': attempts - known[f]} for f in USAGE_FIELDS}}


def percentile(values, quantile):
    if not values:
        return None
    x = sorted(values)
    k = quantile * (len(x) - 1)
    low, high = x[int(k)], x[min(int(k) + 1, len(x) - 1)]
    return low + (high - low) * (k - int(k))


def correct(row, gold):
    return bool(row and row.get('status') == 'ok' and row.get('answer') == gold)


def attempted(row):
    return bool(row and row.get('attempted'))


def outcome_pairs(items, records, answers):
    by_id = {r['id']: r for r in items}
    c = Counter()
    for v in items:
        if v['kind'] != 'variant':
            continue
        p = by_id.get(v['parent_id'])
        if p is None or p['kind'] != 'public' or p['family_id'] != v['family_id'] or p['split'] != v['split']:
            continue
        c['structural_pairs'] += 1
        if not all(attempted(records.get(k)) for k in (p['id'], v['id'])):
            continue
        a, b = (correct(records[k], answers[k]) for k in (p['id'], v['id']))
        c['paired_attempts'] += 1
        c['parent_correct'] += a
        c['both_correct'] += a and b
        c['parent_only_correct'] += a and not b
        c['variant_only_correct'] += not a and b
    return {k: c[k] for k in ('structural_pairs', 'paired_attempts', 'parent_correct', 'both_correct', 'parent_only_correct', 'variant_only_correct')} | {
        'joint_accuracy': engine.ratio(c['both_correct'], c['paired_attempts']),
        'variant_accuracy_given_correct_parent': engine.ratio(c['both_correct'], c['parent_correct']),
    }


def pair_contrast(items, off, on, answers):
    groups = defaultdict(lambda: [0, 0])
    c = Counter()
    for item in items:
        k = item['id']
        if not attempted(off.get(k)) or not attempted(on.get(k)):
            continue
        old, new = correct(off[k], answers[k]), correct(on[k], answers[k])
        c['off_correct'] += old
        c['on_correct'] += new
        c['wrong_to_right'] += not old and new
        c['right_to_wrong'] += old and not new
        bucket = groups[item.get('family_id') or k]
        bucket[0] += int(new) - int(old)
        bucket[1] += 1
        c['matched'] += 1
    return {'total': len(items), **{k: c[k] for k in ('matched', 'off_correct', 'on_correct', 'wrong_to_right', 'right_to_wrong')},
            'accuracy_delta': engine.ratio(c['on_correct'] - c['off_correct'], c['matched']),
            'families': len(groups)}, groups


def confidence_interval(groups, iterations=5000):
    if len(groups) < 2:
        return None
    clusters = [groups[k] for k in sorted(groups)]
    rng = random.Random(SEED)
    estimates = []
    for _ in range(iterations):
        numerator = denominator = 0
        for delta, n in rng.choices(clusters, k=len(clusters)):
            numerator += delta
            denominator += n
        estimates.append(numerator / denominator)
    return [percentile(estimates, 0.025), percentile(estimates, 0.975)]


def source_index(path, sha256):
    if engine.file_sha256(path) != sha256:
        raise engine.EvaluationError('Source strata metadata changed')
    return {r['id']: r['acquisition_origin'] for r in engine.read_jsonl(path)}


def stratify(items, source):
    groups = [('overall', '全部', items)]
    dimensions = {
        'grade': lambda q: str(q['grade']), 'module': lambda q: q['module'],
        'difficulty': lambda q: q['difficulty'], 'figures': lambda q: '带图' if q['image_assets'] else '无图',
        'kind': lambda q: '变式' if q['kind'] == 'variant' else '原题',
        'origin': lambda q: source.get(q['id'], 'unknown') if q['kind'] == 'public' else None,
        'grade_difficulty': lambda q: f"{q['grade']} / {q['difficulty']}",
        'module_figures': lambda q: f"{q['module']} / " + ('带图' if q['image_assets'] else '无图'),
    }
    for dimension, label in dimensions.items():
        index = defaultdict(list)
        for q in items:
            value = label(q)
            if value is not None:
                index[value].append(q)
        groups.extend((dimension, value, index[value]) for value in sorted(index))
    return groups


def clean_usage(rows, metadata):
    observed = usage_summary(rows)
    reserved = engine.budget_usage(metadata)['remote_request_count']
    if reserved > observed['attempts_with_saved_details']:
        gap = reserved - observed['attempts_with_saved_details']
        for field in USAGE_FIELDS:
            observed[field]['unknown'] += gap
    observed['reserved_requests'] = reserved
    return observed


def list_rate(usage, rate):
    p, c = usage['prompt_tokens']['sum_known'], usage['completion_tokens']['sum_known']
    if p is None or c is None:
        return None
    return (p * rate['input'] + c * rate['output']) / 1_000_000


def matching_requests(name, off, on):
    excluded = {'thinking', 'reasoning_effort', 'enable_thinking'}
    if name == 'deepseek-flash':
        excluded.add('temperature')  # Published as ignored in enabled mode.
    return ({k: v for k, v in off.items() if k not in excluded}
            == {k: v for k, v in on.items() if k not in excluded})


def project_cost():
    """Extrapolate the observed dev traffic by modality; this is not an invoice."""
    from formal_eval_v04 import CONFIG, DATA, ROOT, RUNS, tally_precheck, verify_lock
    protocol = verify_lock()
    dev = {r['id']: bool(r['image_assets']) for r in engine.load_dataset(DATA, 'dev')[0]}
    prices = engine.read_json(CONFIG / 'pricing_reference.json')
    gate = tally_precheck()
    cases = []
    for case in gate['conditions']:
        stage, name = case['stage'], case['model']
        path = RUNS / stage / name / 'items'
        rows = [engine.read_json(f) for f in path.glob('*.json')]
        full = stage == 'precheck_main'
        image_n = protocol['images_in_test'] if full else protocol['sample']['images']
        total_n = protocol['test_population'] if full else protocol['sample']['size']
        projected = []
        stats = []
        for is_image, target in ((False, total_n - image_n), (True, image_n)):
            sub = [r for r in rows if r.get('complete') and r.get('attempted') and dev[r['id']] == is_image]
            usage = usage_summary(sub)
            # Estimate nominal traffic from successful final responses only.
            # Unknown-timeout attempts still appear in usage and the request ledger.
            final = [r['attempts'][-1] for r in sub if r['attempts'] and r['attempts'][-1].get('status') == 'received']
            usable = []
            for attempt in final:
                observed = usage_summary([{'attempts': [attempt]}])
                value = list_rate(observed, prices['models'][name])
                if value is not None:
                    usable.append(value)
            projected.append(sum(usable) * target / len(usable) if usable else None)
            stats.append({'images': is_image, 'precheck_questions': len(sub), 'answered_usage_samples': len(usable),
                          'formal_questions': target, 'usage_all_attempts': usage})
        amount = round(sum(projected), 2) if case['passed'] and all(x is not None for x in projected) else None
        cases.append({'condition': stage, 'model': name, 'precheck_gate_passed': case['passed'],
                      'projected_formal_cny': amount, 'strata': stats})
    total = sum(r['projected_formal_cny'] for r in cases if r['projected_formal_cny'] is not None)
    result = {'gate_passed': gate['passed'], 'conditions': cases, 'known_projection_cny': round(total, 2),
              'all_conditions_projected': all(r['projected_formal_cny'] is not None for r in cases),
              'accounted_precheck_requests': gate['requests'], 'scope': prices['scope'],
              'price_sources': prices['models'], 'new_requests': 0,
              'pricing_sha256': engine.file_sha256(CONFIG / 'pricing_reference.json'),
              'protocol_sha256': engine.file_sha256(CONFIG / 'protocol.json'),
              'assumptions': 'Weights dev averages by formal image/text counts; estimates nominal requests only, without future retries.'}
    if all((RUNS / stage / 'batch_summary.json').is_file() and
           engine.read_json(RUNS / stage / 'batch_summary.json').get('finished_at')
           for stage in ('precheck_main', 'precheck_on')):
        engine.write_json(RUNS / 'precheck_gate.json', gate)
    engine.write_json(RUNS / 'budget_projection.json', result)
    return result


def run_records(folder, expected_config, population, expected_count, price_dir=None):
    from formal_eval_v04 import final_response
    if not (folder / 'run.json').is_file():
        return {'available': False, 'complete': False}, {}, []
    metadata = engine.read_json(folder / 'run.json')
    if metadata.get('synthetic') is not False or metadata['identity']['config_sha256'] != engine.digest(engine.normalize_config(expected_config)):
        raise engine.EvaluationError(f'Foreign or synthetic run: {folder.name}')
    validated = engine.score_run(folder)
    journal = folder / 'predictions.jsonl'
    predictions = {r['id']: r for r in engine.read_jsonl(journal)} if journal.is_file() else {}
    if not predictions.keys() <= population:
        raise engine.EvaluationError(f'Run contains unexpected items: {folder.name}')
    details = []
    versions = set()
    summary = Counter()
    timings = []
    recovery_request = (metadata.get('provider_recovery') or {}).get('request') or {}
    recovery_dimension = recovery_request.get('minimum_image_dimension')
    padded_questions = 0
    padded_images = set()
    for row in predictions.values():
        detail = engine.read_json(folder / row['detail_path'])
        response, choice, _ = final_response(detail)
        summary['truncated'] += choice.get('finish_reason') == 'length'
        if isinstance(response.get('model'), str):
            versions.add(response['model'])
        if row.get('attempted'):
            timings.append(row['latency_seconds'])
            if recovery_dimension:
                padded = [image['derived_sha256'] for image in detail.get('image_processing', [])
                          if image['operation'] == 'white_padding' and min(image['derived_dimensions']) == recovery_dimension]
                padded_questions += bool(padded)
                padded_images.update(padded)
        details.append({'attempts': [{'raw_response': {'usage': a['raw_response'].get('usage')}}
                                     if isinstance(a.get('raw_response'), dict) else {} for a in detail['attempts']]})
    usage = clean_usage(details, metadata)
    from formal_eval_v04 import CONFIG
    rate = engine.read_json((price_dir or CONFIG) / 'pricing_reference.json')['models'][folder.name]
    value = list_rate(usage, rate)
    return {'available': True, 'complete': validated['overall']['attempted'] == expected_count and len(predictions) == expected_count,
            'provider_model_ids': sorted(versions), 'truncated': summary['truncated'],
            'recovery_image_padding': {'minimum_dimension': recovery_dimension, 'questions': padded_questions,
                                       'unique_images': len(padded_images)} if recovery_dimension else None,
            'latency_median_seconds': statistics.median(timings) if timings else None,
            'latency_p95_seconds': percentile(timings, 0.95), 'usage': usage,
            'cost': {'known_usage_at_uncached_list_rate_cny': round(value, 2) if value is not None else None,
                     'is_invoice': False, 'rate_source': rate['source']},
            'overall': validated['overall'], 'run_id': metadata['run_id']}, predictions, versions


def write_csv(path, rows):
    if not rows:
        return
    columns = list(dict.fromkeys(k for row in rows for k in row))
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    engine.atomic_write(path, buffer.getvalue().encode('utf-8-sig'))


def snippets(items, main, enabled, answers):
    from formal_eval_v04 import key
    groups = defaultdict(list)
    for q in sorted(items, key=key):
        k = q['id']
        if sum(r.get(k, {}).get('status') == 'ok' and not correct(r[k], answers[k]) for r in main.values()) >= 3:
            groups['多模型共错'].append({'id': k})
        if q['kind'] == 'variant':
            p = q['parent_id']
            matching = [m for m, r in main.items() if correct(r.get(p), answers[p]) and r.get(k, {}).get('status') == 'ok' and not correct(r.get(k), answers[k])]
            if matching:
                groups['母对变错'].append({'id': k, 'parent_id': p, 'models': matching})
        m = [m for m, r in enabled.items() if r.get(k, {}).get('status') == 'ok' and main[m].get(k, {}).get('status') == 'ok'
             and correct(r[k], answers[k]) != correct(main[m][k], answers[k])]
        if m:
            groups['思考开关翻转'].append({'id': k, 'models': m})
    selected, used = {}, set()
    for k in ('多模型共错', '母对变错', '思考开关翻转'):
        selected[k] = [r for r in groups[k] if r['id'] not in used][:6]
        used.update(r['id'] for r in selected[k])
    return selected


def write_chart(path, comparison):
    labels = []
    for y, (name, detail) in enumerate(comparison.items()):
        if not detail['published']:
            continue
        d = detail['groups']['overall']
        labels.append((name, 100 * d['off_correct'] / d['matched'], 100 * d['on_correct'] / d['matched']))
    if not labels:
        return
    blocks = []
    for j, (name, off, on) in enumerate(labels):
        y = 60 + 69 * j
        blocks.extend([f'<text x="12" y="{y}">{html.escape(name)}</text>',
                       f'<rect x="240" y="{y-12}" width="{off*3:.2f}" height="13" fill="#4675ae"/><text x="550" y="{y}">{off:.1f}%</text>',
                       f'<rect x="240" y="{y+10}" width="{on*3:.2f}" height="13" fill="#2c8759"/><text x="550" y="{y+22}">{on:.1f}%</text>'])
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="300" role="img"><title>300题上的思考开关配对准确率对比</title><text x="12" y="25">蓝：关闭　绿：开启（同一批300题）</text>' + ''.join(blocks) + '</svg>'
    engine.atomic_write(path, svg.encode('utf-8'))


def write_summary(path, result):
    profiles, comparison = result['profiles'], result['contrasts']
    lines = ['# EduMathBench v0.4 正式评测', '',
             '主评测覆盖中文初中数学四选一的正式集。思考对照使用事先固定的同一组 300 题。', '']
    if result['precheck_status'] == 'skipped_by_user_after_output_limit_change':
        lines.extend(['正式配置使用新版提示词，输出上限为 16,384 token。'
                      '按用户决定，本轮跳过了新上限下的开发集预检。', ''])

    lines.extend(['## 正式集表现', '',
                  '| 模型 | 正确 / 已尝试 | 正确率 | 有效答案 |', '|---|---:|---:|---:|'])
    ranked = [(name, profiles[name]['overall']) for name in result['ranked_models'] if profiles[name]['available']]
    if result['leaderboard_eligible']:
        ranked.sort(key=lambda entry: (-entry[1]['correct'], entry[0]))
    for name, overall in ranked:
        n = overall['attempted']
        accuracy = f"{overall['correct'] / n:.2%}" if n else '—'
        lines.append(f"| {name} | {overall['correct']} / {n} | {accuracy} | {overall['parsed']} |")
    if not result['leaderboard_eligible']:
        lines.extend(['', '当前数据尚未达到完整排名的发布条件。'])
    lines.extend(['', '正确率以实际尝试数为分母，接口失败、超时和无法提取唯一选项的答卷均计错。'])
    for name, stopped in result['stopped_models'].items():
        lines.append(f"{name} 因成本停止，保留 {stopped['recorded_questions']} 份记录作为部分样本，排名只纳入完整运行。")
    for name, profile in profiles.items():
        padding = profile.get('recovery_image_padding')
        if padding:
            lines.append(f"{name} 恢复运行时将过窄图片的短边补白至 {padding['minimum_dimension']} 像素，"
                         f"共涉及 {padding['questions']} 道已尝试题、{padding['unique_images']} 张不同的派生图。")

    lines.extend(['', '## 思考开关对照', ''])
    if result['contrast_request_effort'] and all(v == 'low' for v in result['contrast_request_effort'].values()):
        lines.extend(['三家开启组均使用各平台的 `low` 档，关闭组复用同题的主评测答卷。', ''])
    lines.extend(['| 模型 | 关闭正确率 | 开启正确率 | 差值（百分点） | 95% 区间（百分点） | 错变对 / 对变错 |',
                  '|---|---:|---:|---:|---:|---:|'])
    for name, detail in comparison.items():
        overall = detail['groups']['overall']
        if detail['published']:
            n = overall['matched']
            lower, upper = overall['95pct_cluster_bootstrap_interval']
            lines.append(f"| {name} | {overall['off_correct'] / n:.2%} | {overall['on_correct'] / n:.2%} | "
                         f"{100 * overall['accuracy_delta']:+.2f} | [{100 * lower:+.2f}, {100 * upper:+.2f}] | "
                         f"{overall['wrong_to_right']} / {overall['right_to_wrong']} |")
        else:
            lines.append(f"| {name}（配对 {overall['matched']} 题，尚未达到报告条件） | — | — | — | — | — |")
    lines.extend(['', '区间按题族重抽样，结论限定在这 300 题。各条件的用时与已返回的 token 用量见资源表。', '',
                  '## 结果文件', '',
                  '- [各分类和交叉分类的正确率](strata.csv)',
                  '- [母题与变式的配对结果](parent_variant_pairs.csv)',
                  '- [思考对照、困难题及带图题统计](thinking_contrast.csv)',
                  '- [思考对照用时与用量](thinking_resources.csv)',
                  '- [完整统计、接口异常和分析案例](formal_report.json)', '',
                  '母题与变式的分差用于描述模型对题目改动的敏感程度。费用按已知用量和参考费率估算，实际费用以平台账单为准。'])
    engine.atomic_write(path, ('\n'.join(lines) + '\n').encode('utf-8'))


def report(*, config_dir=None, run_dir=None, verify_protocol=None, contrast_manifest=None):
    from formal_eval_v04 import CONFIG, DATA, PAIRED, ROOT, RUNS, verify_lock
    CONFIG = config_dir or CONFIG
    RUNS = run_dir or RUNS
    launch = RUNS / 'formal_launch.json'
    if not launch.exists():
        raise engine.EvaluationError('No authorized formal run; there are no formal results to report')
    lock = (verify_protocol or verify_lock)()
    if engine.read_json(launch)['protocol_sha256'] != engine.file_sha256(CONFIG / 'protocol.json'):
        raise engine.EvaluationError('Formal launch and protocol disagree')
    if engine.read_json(launch)['pricing_sha256'] != engine.file_sha256(CONFIG / 'pricing_reference.json'):
        raise engine.EvaluationError('Formal launch and pricing reference disagree')
    items = engine.load_dataset(DATA, 'test')[0]
    all_ids = {q['id'] for q in items}
    cohort_ids = set(engine.read_json(CONFIG / 'test300.json')['ids'])
    cohort = [q for q in items if q['id'] in cohort_ids]
    answers, _ = engine.load_answers(DATA, 'test', all_ids)
    source = source_index(DATA / 'questions.jsonl', lock['questions_sha256'])
    profiles, results, on_profiles, on_results = {}, {}, {}, {}
    contrast_manifest = contrast_manifest or (CONFIG / 'test_on.json')
    thinking_effort = {}
    groups = []
    pairs = []
    for mode, side, ids, count, profiles_map, record_map in (
            ('baseline', 'test_main', all_ids, 1650, profiles, results),
            ('on', 'test_on', cohort_ids, 300, on_profiles, on_results)):
        for entry in engine.read_json(contrast_manifest if mode == 'on' else CONFIG / f'{side}.json')['models']:
            name = entry['output_name']
            cfg = engine.read_json(ROOT / entry['config'])
            if mode == 'on':
                thinking_effort[name] = cfg['backend']['request_extra'].get('reasoning_effort', 'provider_default')
            folder = RUNS / side / name
            p, r, _ = run_records(folder, cfg, ids, count, price_dir=CONFIG)
            stopped = engine.user_stop_record(folder)
            if stopped:
                p['disposition'] = stopped
            profiles_map[name], record_map[name] = p, r
            data = items if mode == 'baseline' else cohort
            if p['available']:
                for dim, label, sub in stratify(data, source):
                    m = engine.group_metrics(sub, r, answers)
                    groups.append({'mode': mode, 'model': name, 'dimension': dim, 'group': label,
                                   'descriptive_only': bool(stopped) or len(sub) < 20, **{k: v for k, v in m.items() if k != 'status_counts'}})
                pairs.append({'mode': mode, 'model': name, 'descriptive_only': bool(stopped), **outcome_pairs(data, r, answers)})
    comparison = {}
    flips = []
    resource_rows = []
    prices = engine.read_json(CONFIG / 'pricing_reference.json')['models']
    for name in sorted(PAIRED):
        off, on = results[name], on_results[name]
        known_models = (profiles[name].get('provider_model_ids', []), on_profiles[name].get('provider_model_ids', []))
        model_match = len(known_models[0]) == 1 and known_models[0] == known_models[1]
        main_folder, on_folder = RUNS / 'test_main' / name, RUNS / 'test_on' / name
        request_match = True
        matched_details = {'off': [], 'on': []}
        for item in cohort:
            k = item['id']
            if not attempted(off.get(k)) or not attempted(on.get(k)):
                continue
            raw_off = engine.read_json(main_folder / off[k]['detail_path'])
            raw_on = engine.read_json(on_folder / on[k]['detail_path'])
            rq0, rq1 = raw_off['raw_request'], raw_on['raw_request']
            for mode, detail in (('off', raw_off), ('on', raw_on)):
                matched_details[mode].append({'latency_seconds': detail['latency_seconds'], 'attempts': [
                    {'raw_response': {'usage': a['raw_response'].get('usage')}} if isinstance(a.get('raw_response'), dict) else {}
                    for a in detail['attempts']]})
            request_match &= matching_requests(name, rq0, rq1)
        slices = {'overall': cohort, 'hard': [q for q in cohort if q['difficulty'] == '困难'],
                  'image': [q for q in cohort if q['image_assets']]}
        comparisons = {}
        for group, selected in slices.items():
            v, clusters = pair_contrast(selected, off, on, answers)
            if group == 'overall' and v['matched'] == 300 and model_match and request_match:
                v['95pct_cluster_bootstrap_interval'] = confidence_interval(clusters)
            comparisons[group] = v
            flips.append({'model': name, 'group': group, **v})
        resources = {}
        for mode, records in matched_details.items():
            usage = usage_summary(records)
            latency = [r['latency_seconds'] for r in records]
            cost = list_rate(usage, prices[name])
            r = {'matched_questions': len(records), 'latency_median_seconds': statistics.median(latency) if latency else None,
                 'latency_p95_seconds': percentile(latency, 0.95),
                 'known_usage_uncached_list_rate_cny': round(cost, 4) if cost is not None else None}
            resources[mode] = {**r, 'usage': usage}
            resource_rows.append({'model': name, 'mode': mode, **r, **{f'{f}_{k}': usage[f][k]
                                  for f in USAGE_FIELDS for k in ('sum_known', 'unknown')}})
        comparison[name] = {'published': comparisons['overall']['matched'] == 300 and model_match and request_match,
                            'provider_model_match': model_match, 'request_match': request_match, 'groups': comparisons,
                            'off_pairs': outcome_pairs(cohort, off, answers), 'on_pairs': outcome_pairs(cohort, on, answers),
                            'resources_on_matched_questions': resources}
    ranked_profiles = {name: p for name, p in profiles.items() if not p.get('disposition')}
    stopped_profiles = {name: p['disposition'] for name, p in profiles.items() if p.get('disposition')}
    leaderboard_eligible = bool(ranked_profiles) and all(p['complete'] and len(p.get('provider_model_ids', [])) == 1 for p in ranked_profiles.values())
    out = RUNS / 'reports'
    result = {'complete': leaderboard_eligible and all(r['published'] for r in comparison.values()),
              'leaderboard_eligible': leaderboard_eligible, 'ranked_models': list(ranked_profiles), 'stopped_models': stopped_profiles,
              'profiles': profiles, 'on_profiles': on_profiles,
              'contrast_request_effort': thinking_effort, 'contrast_manifest_sha256': engine.file_sha256(contrast_manifest),
              'contrasts': comparison, 'cases': snippets(items, {m: results[m] for m in ranked_profiles},
                                                          {m: on_results[m] for m in PAIRED if comparison[m]['published']}, answers),
              'protocol': lock['version'], 'precheck_status': lock.get('precheck_status', 'passed')}
    engine.write_json(out / 'formal_report.json', result)
    write_csv(out / 'strata.csv', groups)
    write_csv(out / 'parent_variant_pairs.csv', pairs)
    write_csv(out / 'thinking_contrast.csv', flips)
    write_csv(out / 'thinking_resources.csv', resource_rows)
    write_chart(out / 'thinking_contrast.svg', comparison)
    write_summary(out / '阶段汇报.md', result)
    return result
