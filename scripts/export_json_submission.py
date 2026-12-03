"""Export the frozen EduMathBench release in the course JSON template format."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import eval_engine as engine


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/benchmark_web_v0.4_text'
TEMPLATE = ROOT / '高考数据集_JSON模板/question.template.json'
OUTPUT = ROOT / 'deliverables/EduMathBench_JSON提交版'
GRADES = {7: '七年级', 8: '八年级', 9: '九年级'}
DIFFICULTY = {'基础': 'easy', '中等': 'medium', '困难': 'hard'}
SITES = {
    'zy.21cnjy.com': '21世纪教育网', 'www.tiku.cn': '牛题库', 'www.jyeoo.com': '菁优网',
    'www.yeyulingfeng.com': '夜雨聆风', 'www.renrendoc.com': '人人文库',
}
PLACEHOLDER = re.compile(r'(?<!!)\[图[0-9]+\]')
PAPER_TITLE = re.compile(r'(?:试卷|模拟卷|测试卷|单元卷|期中卷|期末卷|月考卷|期[中末]数学（教师版）)')
SOURCE_YEAR = re.compile(r'^\s*[（(]?(20\d{2})(?:[春秋]|年(?!版)|\s*北京)')


def require(condition, detail):
    if not condition:
        raise engine.EvaluationError(detail)


def known(value):
    if isinstance(value, str):
        return value.strip() if value.strip().lower() not in {
            '', 'unknown', 'mixed', 'unreported', 'pending', 'n/a', '未知', '未标注',
        } else None
    return value


def time_with_zone(value):
    if not isinstance(value, str):
        return None
    try:
        return value if datetime.fromisoformat(value).utcoffset() is not None else None
    except ValueError:
        return None


def source_fields(defaults, source, *, site=None, source_id=None, collected_at=None, provenance=None):
    url = known(source.get('url') or source.get('source_url'))
    parsed = urlsplit(url or '')
    if url:
        require(parsed.scheme in {'http', 'https'} and parsed.hostname and parsed.username is None,
                f'Invalid source URL for {source_id or source.get("id")}')
    provenance = provenance or {}
    page = provenance.get('question_page')
    return {**defaults,
            'name': known(site) or SITES.get(parsed.hostname, parsed.hostname),
            'type': 'pdf' if parsed.path.lower().endswith('.pdf') else 'website' if url else None,
            'url': url,
            'page_numbers': [page] if type(page) is int and page > 0 else [],
            'original_question_id': known(source_id),
            'collected_at': time_with_zone(collected_at),
            'license': known(source.get('license')),
            'attribution': known(source.get('attribution'))}


def exam_fields(defaults, source, grade, variant):
    title = known(source.get('title')) if not variant else None
    paper_name = title if title and PAPER_TITLE.search(title) and '汇编' not in title else None
    # A school term label can provide a calendar year without providing the full paper title.
    year_match = SOURCE_YEAR.search(title or '')
    year = int(year_match[1]) if year_match and (paper_name or '•' in title) and '学年' not in title else None
    region = known(source.get('region')) if paper_name else None
    return {**defaults, 'education_stage': '初中', 'grade': GRADES[grade], 'subject': '数学',
            'name': paper_name, 'year': year, 'region': region}


def frozen_source(source_root):
    manifest = engine.read_json(source_root / 'manifest.json')
    questions = source_root / 'questions.jsonl'
    require(engine.file_sha256(questions) == manifest['questions_sha256'], 'Source questions SHA-256 mismatch')
    rows = engine.read_jsonl(questions)
    by_id = {row['id']: row for row in rows}
    require(len(by_id) == len(rows), 'Duplicate source question ID')
    input_map, splits = {}, {}
    for name in ('all', 'dev', 'test', 'debug'):
        inputs, _ = engine.load_dataset(source_root, name)
        ids = [item['id'] for item in inputs]
        answers, _ = engine.load_answers(source_root, name, set(ids))
        original_ids = (set(by_id) if name == 'all' else
                        {r['id'] for r in rows if r['debug_subset']} if name == 'debug' else
                        {r['id'] for r in rows if r['split'] == name})
        require(set(ids) == original_ids, f'{name} membership differs from frozen evaluation files')
        for item in inputs:
            identifier = item['id']
            row = by_id[identifier]
            for key in ('question', 'options', 'grade', 'module', 'difficulty', 'family_id', 'parent_id', 'split'):
                require(row[key] == item[key], f'{identifier}: frozen {name} {key} differs')
            normalized_assets = []
            for asset in row['image_assets']:
                field = asset['field']
                field = 'options.' + field[-1].upper() if field.startswith('option_') else field
                normalized_assets.append({**asset, 'field': field})
            require(normalized_assets == item['image_assets'], f'{identifier}: frozen {name} assets differ')
            require(row['answer'] == answers[identifier] and row['source_type'] == item['kind'],
                    f'{identifier}: frozen {name} answer or question type differs')
        splits[name] = ids
        if name == 'all':
            input_map = {item['id']: item for item in inputs}
    require(set(splits['debug']) <= set(splits['dev']), 'Debug group must be part of development set')
    return rows, by_id, input_map, splits, manifest


def bind_assets(item, source_root, output_root, image_hashes):
    identifier = item['id']
    fields = {'question': item['question'], **{'options.' + key: val for key, val in item['options'].items()}}
    assets = []
    for number, asset in enumerate(item['image_assets'], 1):
        field, placeholder = asset['field'], asset['placeholder']
        stem = field == 'question' and asset['role'] == 'stem'
        choice = re.fullmatch(r'options\.([ABCD])', field)
        require(stem or (choice and asset['role'] == 'option'), f'{identifier}: unsupported image field {field}')
        require(asset.get('contains_answer_or_solution') is False, f'{identifier}: image contains answer or explanation')
        require(PLACEHOLDER.fullmatch(placeholder) and fields[field].count(placeholder) == 1,
                f'{identifier}: missing or ambiguous image placeholder {placeholder}')
        path = engine.contained_path(source_root, asset['path'])
        checksum = asset['sha256']
        suffix = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif'}.get(asset['mime_type'])
        require(suffix and re.fullmatch(r'[0-9a-f]{64}', checksum), f'{identifier}: unsupported image MIME or digest')
        relative = f'images/{checksum}{suffix}'
        if relative not in image_hashes:
            require(engine.file_sha256(path) == checksum, f'{identifier}: source image SHA-256 mismatch')
            copyfile(path, output_root / relative)
            require(engine.file_sha256(output_root / relative) == checksum, f'{identifier}: copied image SHA-256 mismatch')
            image_hashes[relative] = checksum
        choice_id = choice[1] if choice else None
        caption = placeholder[1:-1]
        fields[field] = fields[field].replace(placeholder, f'![{caption}]({relative})', 1)
        assets.append({'asset_id': f'fig_{number}', 'path': relative, 'type': 'image',
                       'role': 'question' if stem else 'choice', 'choice_id': choice_id,
                       'caption': caption, 'alt_text': None})
    require(not any(PLACEHOLDER.search(value) for value in fields.values()), f'{identifier}: unbound image placeholder')
    primary = next((asset for asset in assets if asset['role'] == 'question'), assets[0] if assets else None)
    return fields['question'], {k: fields[f'options.{k}'] for k in item['options']}, assets, primary and primary['path']


def convert(row, by_id, item, template, source_root, output_root, image_hashes):
    record = deepcopy(template)
    metadata = record['metadata']
    variant = row['source_type'] == 'variant'
    source = row['source']
    review = row['release_review']
    review_basis = review['status']
    parent_id = row['parent_id'] or None
    parent = by_id.get(parent_id)
    require((variant and parent and parent['source_type'] == 'public' and parent['split'] == row['split']
             and parent['family_id'] == row['family_id']) or (not variant and not parent_id),
            f"{row['id']}: invalid parent or family linkage")

    question, choices, assets, main_image = bind_assets(item, source_root, output_root, image_hashes)
    require(question.strip() and set(choices) == set('ABCD') and all(v.strip() for v in choices.values())
            and row['answer'] in choices, f"{row['id']}: invalid four-option question")
    record.update(id=row['id'], question=question, choices=choices, answers=[row['answer']], img_url=main_image)
    metadata['assets'] = assets
    defaults = metadata['source']
    if variant:
        metadata['source'] = {**defaults, 'name': 'EduMathBench 变式题', 'type': 'synthetic'}
    else:
        metadata['source'] = source_fields(defaults, source, site=row.get('source_site'),
                                          source_id=row.get('source_question_id'),
                                          collected_at=row.get('collected_at'), provenance=row.get('provenance'))
        require(metadata['source']['name'] and metadata['source']['url'], f"{row['id']}: untraceable source")
    metadata['exam'] = exam_fields(metadata['exam'], source, row['grade'], variant)
    source_number = known((row.get('provenance') or {}).get('question_number')) if not variant else None
    metadata['position'].update(parent_id=parent_id, group_id=row['family_id'],
                                question_number=str(source_number) if source_number is not None else None)

    points = list(dict.fromkeys(p for p in [*(row.get('knowledge_path') or []), row['knowledge_point']] if known(p)))
    basis = (row.get('difficulty_basis') or row.get('retained_label_basis') or row['difficulty_annotation'].get('reason'))
    metadata['content'].update(knowledge_points=points, difficulty=DIFFICULTY[row['difficulty']],
                               difficulty_basis=known(basis), tags=[row['module'], '变式题' if variant else '原题'])
    if variant:
        answer_source = 'EduMathBench 变式题定稿答案'
    elif review_basis == 'program_checked_cached_replacement':
        answer_source = '源站答案区域（程序提取）'
    else:
        answer_source = 'EduMathBench 成员复核版答案'
    metadata['answer'].update(explanation=known(row['solution']), answer_source=answer_source)

    issues = []
    if not variant:
        issues += [f'{label}未确认' for key, label in (('name', '原卷名称'), ('year', '考试年份'))
                   if metadata['exam'][key] is None]
    if review_basis == 'program_checked_cached_replacement':
        issues.append('该发布记录仅经程序核验')
    metadata['quality'].update(status='needs_review' if issues else 'verified',
                               transcription_method='manual' if (row.get('provenance') or {}).get('format')
                               == 'rendered_pdf_transcription' else 'import', issues=issues)
    metadata['provenance'].update(created_at=time_with_zone(row.get('authored_at')),
                                  transformations=['转换为课程 JSON 模板'] + (['图片占位符转换为 Markdown 本地引用'] if assets else []))

    extensions = {'benchmark_split': row['split'], 'debug_subset': row['debug_subset'], 'question_kind': row['source_type'],
                  'module': row['module'], 'acquisition_origin': row['acquisition_origin'], 'review_basis': review_basis,
                  'display_no': row['display_no'], 'review_no': row['review_no'], 'input_modality': row['input_modality'],
                  'upstream_risk_flags': row['risk_flags']}
    if variant:
        extensions['parent_source'] = source_fields(defaults, parent['source'], site=parent.get('source_site'),
                                                    source_id=parent.get('source_question_id'),
                                                    collected_at=parent.get('collected_at'), provenance=parent.get('provenance'))
        extensions['generation_method'] = row['generation_metadata'].get('method')
    else:
        optional = {'source_record_id': source.get('id'), 'source_title': source.get('title'),
                    'source_reference': source.get('reference'), 'source_material_year': source.get('material_year'),
                    'source_region': source.get('region'), 'source_accessed_at': time_with_zone(source.get('accessed_at')),
                    'source_raw_sha256': row.get('raw_sha256') or (row.get('provenance') or {}).get('source_pdf_sha256'),
                    'source_access_status': source.get('access_status'), 'source_reuse_status': source.get('reuse_status'),
                    'source_difficulty_label': row.get('source_difficulty_label'), 'source_difficulty_value': row.get('source_difficulty_value')}
        extensions.update({key: v for key, val in optional.items() if (v := known(val)) is not None})
        if row['additional_sources']:
            extensions['additional_sources'] = [source_fields(defaults, other, provenance=other.get('provenance'))
                                                for other in row['additional_sources']]
    metadata['extensions'] = extensions
    return record


def validate_export(folder, expected, items, template, image_hashes):
    path = folder / 'questions.jsonl'
    on_disk = engine.read_jsonl(path)
    require(on_disk == expected, 'JSONL round trip changed records')
    group_splits, exam_splits = defaultdict(set), defaultdict(set)
    for r in on_disk:
        i = r['id']
        m = r['metadata']
        require(r.keys() == template.keys() and m.keys() == template['metadata'].keys(), f'{i}: template shape differs')
        for key, fields in template['metadata'].items():
            if key != 'extensions' and isinstance(fields, dict):
                require(m[key].keys() == fields.keys(), f'{i}: metadata.{key} differs from template')
        fields = {'question': r['question'], **{f'options.{k}': v for k, v in r['choices'].items()}}
        original = items[i]
        require(len(m['assets']) == len(original['image_assets']), f'{i}: asset count differs')
        for a, source in zip(m['assets'], original['image_assets'], strict=True):
            field = 'question' if a['role'] == 'question' else f"options.{a['choice_id']}"
            require(field == source['field'] and image_hashes.get(a['path']) == source['sha256'], f'{i}: asset binding differs')
            link = f"![{a['caption']}]({a['path']})"
            require(fields[field].count(link) == 1, f'{i}: linked image was lost or repeated')
            fields[field] = fields[field].replace(link, source['placeholder'], 1)
        require(fields == {'question': original['question'], **{f'options.{k}': v for k, v in original['options'].items()}},
                f'{i}: text differs from frozen inputs after reversing image links')
        require(r['img_url'] in {a['path'] for a in m['assets']} if m['assets'] else r['img_url'] is None,
                f'{i}: primary image is inconsistent')
        split = m['extensions']['benchmark_split']
        group_splits[m['position']['group_id']].add(split)
        if title := m['exam']['name']:
            exam_splits[(title, m['exam']['year'], m['source']['url'])].add(split)
    require(all(len(splits) == 1 for splits in group_splits.values()), 'A question family spans development and test')
    return sum(len(splits) > 1 for splits in exam_splits.values())


def export(source_root, template_path, output):
    source_root, output = source_root.resolve(), output.resolve()
    template = engine.read_json(template_path)
    require(template.get('schema_version') == '1.0.0' and template.get('question_type') == 'single_choice',
            'Expected course template v1.0.0 for single-choice records')
    rows, by_id, inputs, splits, source_manifest = frozen_source(source_root)
    require(len(rows) == 1800 and len(splits['dev']) == 150 and len(splits['test']) == 1650
            and len(splits['debug']) == 100 and Counter(r['source_type'] for r in rows) == {'public': 1500, 'variant': 300},
            'Source counts differ from the expected EduMathBench release')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.edumath-json-', dir=output.parent) as temporary:
        stage = Path(temporary).resolve() / 'package'
        require(stage.parent.parent == output.parent, 'Staging directory is outside the intended destination')
        (stage / 'images').mkdir(parents=True)
        (stage / 'splits').mkdir()
        image_hashes = {}
        records = [convert(row, by_id, inputs[row['id']], template, source_root, stage, image_hashes) for row in rows]
        destination = stage / 'questions.jsonl'
        with destination.open('w', encoding='utf-8', newline='\n') as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n')
        cross_exam = validate_export(stage, records, inputs, template, image_hashes)
        split_files = {}
        for name in ('dev', 'test', 'debug'):
            path = f'splits/{name}_ids.txt'
            (stage / path).write_bytes(('\n'.join(splits[name]) + '\n').encode('utf-8'))
            split_files[name] = {'path': path, 'count': len(splits[name]), 'sha256': engine.file_sha256(stage / path)}
        manifest = {
            'dataset': 'EduMathBench', 'schema_version': template['schema_version'], 'source_version': source_manifest['version'],
            'template_sha256': engine.file_sha256(template_path), 'source_questions_sha256': source_manifest['questions_sha256'],
            'questions': {'path': 'questions.jsonl', 'encoding': 'UTF-8', 'sha256': engine.file_sha256(destination),
                          'attempted': len(rows), 'valid': len(records), 'failed': 0, 'skipped': 0},
            'splits': split_files, 'question_kinds': dict(Counter(r['source_type'] for r in rows)),
            'acquisition_origins': dict(Counter(r['acquisition_origin'] for r in rows)),
            'images': {'questions': sum(bool(r['img_url']) for r in records), 'references': sum(len(r['metadata']['assets']) for r in records),
                       'unique_files': len(image_hashes), 'sha256_by_path': image_hashes},
            'quality_status': dict(Counter(r['metadata']['quality']['status'] for r in records)),
            'missing_original_exam_name': sum(r['metadata']['exam']['name'] is None for r in records
                                              if r['metadata']['extensions']['question_kind'] == 'public'),
            'missing_original_exam_year': sum(r['metadata']['exam']['year'] is None for r in records
                                              if r['metadata']['extensions']['question_kind'] == 'public'),
            'identified_exam_groups_spanning_dev_and_test': cross_exam,
            'notes': ['图像路径相对于本文件所在目录。主图优先取首张题干图，只有选项图时取第一张选项图。',
                      '原始题库的 ID、题族和评测划分原样保留，调试集是开发集子集。',
                      '已识别原卷的跨集合统计限于原卷名和来源链接都可确认的记录。',
                      '试卷名、考试年份等缺失用 null 表示。needs_review 也包含来源元信息未确认的记录。',
                      '来源通过网站、链接、题号及现有摘要追溯，原始缓存网页和扫描件未随提交目录复制。'],
        }
        engine.write_json(stage / 'manifest.json', manifest)
        if output.exists():
            require(output.is_dir(), f'Submission destination is not a directory: {output}')
            actual = {p.relative_to(output): engine.file_sha256(p) for p in output.rglob('*') if p.is_file()}
            expected = {p.relative_to(stage): engine.file_sha256(p) for p in stage.rglob('*') if p.is_file()}
            require(actual == expected, f'Existing submission differs. Choose a new --output directory: {output}')
        else:
            stage.rename(output)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DATA)
    parser.add_argument('--template', type=Path, default=TEMPLATE)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = export(args.source, args.template, args.output)
    print(json.dumps({k: v for k, v in result.items() if k not in {'images', 'notes'}}, ensure_ascii=False))
