"""Build a text-format derivative of the frozen question bank using audited image transcriptions."""
from __future__ import annotations

import argparse
import copy
import csv
import json
import re
import shutil
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from build_reviewed_release import ROOT, dump, export, jsonl, read, sha
from eval_engine import load_dataset, load_answers
import web_benchmark_viewer as viewer


SOURCE = ROOT / 'data/benchmark_web_v0.3'
OUTPUT = ROOT / 'data/benchmark_web_v0.4_text'
TRANSCRIPTIONS = ROOT / 'config/question_image_transcriptions_v0.3.json'
VERSION = 'benchmark-web-v0.4-text'
FIELDS = ('question', 'option_a', 'option_b', 'option_c', 'option_d')
SOURCE_MARKER = re.compile(r'\[图片:[a-f0-9]+\]|<ImageHere>')
FIGURE_MARKER = re.compile(r'\[图\d+\]')
EXISTING_MATH = re.compile(r'(?<!\\)\$\$[\s\S]+?\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$')
BLANK_STEM_ID = 'EMB-P-WEB2-TIKU-1880983'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def field_text(row, field):
    return row['question'] if field == 'question' else row['options'][field[-1].upper()]


def set_field(row, field, value):
    if field == 'question':
        row['question'] = value
    else:
        row['options'][field[-1].upper()] = value


def replace_markers(text, replacements):
    math_ranges = [match.span() for match in EXISTING_MATH.finditer(text)]

    def replace(match):
        replacement, math = replacements[match[0]]
        if not math:
            return replacement
        if any(start < match.start() < end for start, end in math_ranges):
            return replacement
        return f' \u0024{replacement}\u0024 '

    return SOURCE_MARKER.sub(replace, text).strip()


def convert_question(original, decisions):
    row = copy.deepcopy(original)
    if not row['image_assets']:
        return row, []
    retained = []
    changes = []
    for field in FIELDS:
        before = field_text(row, field)
        replacements = {}
        for asset in (a for a in row['image_assets'] if a['field'] == field):
            marker = asset['placeholder']
            key = asset['sha256']
            require(marker in before and marker not in replacements, f'Invalid image binding: {row["id"]} {field}')
            decision = decisions[key]
            action = decision['action']
            if action in {'figure', 'table'}:
                figure = f'[图{len(retained)+1}]'
                retained.append(asset | {'placeholder': figure, 'placeholder_index': len(retained)})
                replacement = figure
                if action == 'table':
                    replacement = f'{decision["text"]}\n原表{figure}'
                replacements[marker] = (replacement, False)
            elif action == 'formula':
                replacements[marker] = (decision['text'], True)
            elif action in {'blank', 'redundant'}:
                if action == 'redundant':
                    require(row['id'] == decision['id'] and field == 'question' and
                            decision['required_context'] in before, f'Redundant image context changed: {row["id"]}')
                replacements[marker] = ('', False)
            else:
                raise ValueError(f'Unknown asset action: {action}')
            changes.append({'field': field, 'sha256': key, 'source_path': asset['path'],
                            'old_marker': marker, 'action': action, 'replacement': replacements[marker][0]})
        if not replacements:
            continue
        after = replace_markers(before, replacements)
        if field == 'question' and row['id'] == BLANK_STEM_ID:
            # The original HTML places a 1-pixel spacer at this broken clause.
            after, edits = re.subn(r'则满足关于的方程', r'则关于 x 的方程', after)
            after = re.sub(r'\s+有实数根', '有实数根', after)
            require(edits == 1, 'Blank-stem wording no longer matches the source')
        if FIGURE_MARKER.sub('', after).strip() == '':
            prefix = '见题干配图' if field == 'question' else f'见选项{field[-1].upper()}配图'
            after = prefix + after
        set_field(row, field, after)
    row['image_assets'] = retained
    row['input_modality'] = 'text_image' if retained else 'text'
    return row, changes


def validate_rows(old_rows, rows, output, decisions):
    require(len(old_rows) == len(rows) == 1800, 'Expected 1800 questions')
    before = {row['id']: row for row in old_rows}
    require(len(before) == 1800 and set(before) == {row['id'] for row in rows}, 'Question IDs changed')
    image_only_options = []
    for row in rows:
        original = before[row['id']]
        allowed = {'question', 'options', 'image_assets', 'input_modality'}
        require({k: v for k, v in row.items() if k not in allowed} ==
                {k: v for k, v in original.items() if k not in allowed}, f'Metadata changed: {row["id"]}')
        expected_figures = Counter((asset['field'], asset['sha256']) for asset in original['image_assets']
                                   if decisions[asset['sha256']]['action'] in {'figure', 'table'})
        require(expected_figures == Counter((asset['field'], asset['sha256']) for asset in row['image_assets']),
                f'Original figure lost or reassigned: {row["id"]}')
        for field in FIELDS:
            content = field_text(row, field)
            require(content.strip() and not SOURCE_MARKER.search(content),
                    f'Missing text or old image token: {row["id"]} {field}')
            markers = {a['placeholder'] for a in row['image_assets'] if a['field'] == field}
            require(markers == set(FIGURE_MARKER.findall(content)), f'Figure marker mismatch: {row["id"]} {field}')
            if field != 'question' and content.startswith(f'见选项{field[-1].upper()}配图'):
                image_only_options.append({'id': row['id'], 'option': field[-1].upper(), 'figures': sorted(markers)})
    with (output/'questions.csv').open(encoding='utf-8-sig', newline='') as f:
        require([json.loads(row['record_json']) for row in csv.DictReader(f)] == rows, 'CSV round-trip mismatch')
    for split in ('all', 'dev', 'debug', 'test'):
        for folder, name in (('answers', f'{split}_answers.jsonl'), ('splits', f'{split}_ids.txt')):
            relative = Path(folder) / name
            require(sha(output/relative) == sha(SOURCE/relative), f'{relative} changed')
        inputs, _ = load_dataset(output, split)
        load_answers(output, split, {row['id'] for row in inputs})
    return image_only_options


def render_viewer(output, rows=None):
    if rows is None:
        rows = read(output/'questions.jsonl')
    template = viewer.TEMPLATE
    start = template.index('<p class="muted">')
    end = template.index('</p>', start) + len('</p>')
    intro = '<p class="muted">v0.4 文字格式版 · 1800题。分数、根式和方程等已转为可复制的公式文本；图形选项、原始图表和题干配图保留。</p>'
    template = template[:start] + intro + template[end:]
    template = template.replace('EduMathBench · 网页题源重建版', 'EduMathBench · v0.4 文字格式版')
    template = template.replace(r'\[图片:[a-f0-9]+\]|<ImageHere>', r'\[图片:[a-f0-9]+\]|<ImageHere>|\[图\d+\]')
    template = template.replace("const id=text('div',q.id)", "const id=text('div','展示编号 '+q.display_no+' · '+q.id)")
    template = template.replace("block(review,'状态：'+q.status+'；未完成正式数学复核。');",
                                "block(review,'复核与修订状态：'+q.release_review.status);")
    viewer.render(rows, output_path=output/'完整题库浏览.html', asset_root=output, template=template)


@contextmanager
def release_stage(output):
    parent = output.parent.resolve()
    # A private tempfile on Windows can pass its restricted ACL on to the
    # release. Use a unique sibling so the release inherits the output parent.
    stage = parent / f'.text-bank-{uuid4().hex}'
    stage.mkdir()
    try:
        yield stage
    finally:
        if stage.exists():
            require(stage.resolve() == stage, f'Staging directory redirected: {stage}')
            shutil.rmtree(stage)


def build(output):
    output = output.resolve()
    require(not output.exists(), f'Output already exists: {output}')
    source_manifest = json.loads((SOURCE/'manifest.json').read_text(encoding='utf-8'))
    dictionary = json.loads(TRANSCRIPTIONS.read_text(encoding='utf-8'))
    data_hash = sha(SOURCE/'questions.jsonl')
    require(data_hash == dictionary['source_questions_sha256'] == source_manifest['questions_sha256'],
            'Transcriptions are bound to a different source version')
    decisions = dictionary['assets']
    old_rows = read(SOURCE/'questions.jsonl')
    assets = {a['path']: a['sha256'] for row in old_rows for a in row['image_assets']}
    require(set(assets.values()) == set(decisions), 'The transcription inventory must classify every source image')
    for path, digest in assets.items():
        require(sha(SOURCE/path) == digest, f'Source image hash mismatch: {path}')
    rows = []
    ledger = []
    for original in old_rows:
        row, changes = convert_question(original, decisions)
        rows.append(row)
        if changes:
            ledger.append({'id': row['id'], 'display_no': row['display_no'], 'split': row['split'],
                           'changes': changes,
                           'changed_fields': {field: {'before': field_text(original, field), 'after': field_text(row, field)}
                                              for field in FIELDS if field_text(original, field) != field_text(row, field)}})

    output.parent.mkdir(parents=True, exist_ok=True)
    with release_stage(output) as stage:
        for path, digest in assets.items():
            if decisions[digest]['action'] in {'figure', 'table'}:
                target = stage/path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(SOURCE/path, target)
                require(sha(target) == digest, f'Copied figure hash mismatch: {path}')
        manifest, stats = export(rows, source_manifest['source_build'], output=stage, version=VERSION)
        manifest.update(status='format_derivative_ready_for_local_validation', created_date='2026-11-19',
                        format_source={'version': source_manifest['version'], 'questions_sha256': data_hash,
                                       'manifest_sha256': sha(SOURCE/'manifest.json'),
                                       'transcriptions_sha256': sha(TRANSCRIPTIONS),
                                       'previous_model_results_apply_to_source_only': True})
        dump(stage/'manifest.json', manifest)
        image_only_options = validate_rows(old_rows, rows, stage, decisions)
        jsonl(stage/'reports/transcription_ledger.jsonl', ledger)
        counts = Counter(change['action'] for item in ledger for change in item['changes'])
        summary = {
            'version': VERSION, 'questions_checked': len(rows), 'text_fields_checked': len(rows)*len(FIELDS),
            'source_image_occurrences': sum(counts.values()), 'unique_images_reviewed': len(decisions),
            'actions_by_reference': dict(counts),
            'unique_assets_by_action': dict(Counter(decision['action'] for decision in decisions.values())),
            'with_figures_before': sum(bool(row['image_assets']) for row in old_rows),
            'with_figures_after': stats['with_necessary_images'],
            'figure_occurrences_after': stats['asset_occurrences'],
            'figure_only_options': len(image_only_options),
            'questions_with_figure_only_options': len({item['id'] for item in image_only_options}),
            'figure_only_option_records': image_only_options,
            'changed_fields': sum(len(item['changed_fields']) for item in ledger),
            'changed_questions': sum(bool(item['changed_fields']) for item in ledger),
            'changed_dev_questions': sum(bool(item['changed_fields']) and item['split'] == 'dev' for item in ledger),
            'answers_and_splits_byte_identical': True, 'retained_figures_byte_identical': True,
            'csv_roundtrip': True, 'api_calls': 0,
        }
        dump(stage/'reports/text_format_validation.json', summary)
        render_viewer(output=stage, rows=rows)
        (stage/'使用说明.txt').write_text(
            'v0.4 文字格式版来自 v0.3。可双击“完整题库浏览.html”离线查看。'
            '\n浏览页可按带图题、无图题筛选。题干、选项中的原图或图表计入配图，答案图片不计入。'
            '\nquestions.jsonl 和 questions.csv 保存完整题目。inputs、answers、splits 与旧版结构兼容。'
            '\n题干和选项中的公式使用 LaTeX 文本。[图n] 对应同一字段的原图。图形本身是选项时，选项文字指向该图。'
            '\nreports 中有逐题改动、新旧文本对照和检查数量。图中转出的文本通过识读原图建立，程序负责应用及核验。'
            '\n此前开发集成绩属于 v0.3。文字化会改变实际输入，不能沿用旧成绩作为本版实测结果。\n', encoding='utf-8')
        require(stage.resolve() == stage and stage.parent == output.parent,
                f'Staging directory redirected: {stage}')
        require(not output.exists(), f'Output already exists: {output}')
        stage.rename(output)
    return {k: v for k, v in summary.items() if k != 'figure_only_option_records'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--viewer-only', action='store_true', help='Refresh the offline HTML from the existing dataset')
    args = parser.parse_args()
    if args.viewer_only:
        render_viewer(args.output.resolve())
    else:
        print(json.dumps(build(args.output.resolve()), ensure_ascii=False))
