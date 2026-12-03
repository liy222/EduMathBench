"""Convert the course submission to the ten-field question collection template."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
from shutil import copyfile
from tempfile import TemporaryDirectory

from export_json_submission import (
    DATA, OUTPUT, ROOT, TEMPLATE, engine, frozen_source, require, validate_export,
)


COLLECTION_TEMPLATE = ROOT / '数据集收集模板/question.simple.template.json'
COLLECTION_OUTPUT = ROOT / 'deliverables/EduMathBench_数据集收集模板提交版'
FIELDS = (
    'question_type', 'question', 'img_url', 'choices', 'answers',
    'grade', 'subject', 'source', 'source_url', 'meta_data',
)


def source_description(metadata):
    source, exam, position = (metadata[key] for key in ('source', 'exam', 'position'))
    parts = [source['name']]
    if source['type'] == 'synthetic':
        return f"{parts[0]}（母题 {position['parent_id']}）"
    parts.extend(str(value) for value in (exam['year'], exam['region'], exam['name']) if value is not None)
    if position['question_number'] is not None:
        parts.append(f"第 {position['question_number']} 题")
    if source['original_question_id'] is not None:
        parts.append(f"原站题号 {source['original_question_id']}")
    return ' / '.join(parts)


def convert_record(record, frozen):
    metadata = record['metadata']
    image_paths = list(dict.fromkeys(asset['path'] for asset in metadata['assets']))
    return {
        'question_type': record['question_type'],
        'question': record['question'],
        'img_url': record['img_url'],
        'choices': record['choices'],
        'answers': record['answers'],
        'grade': frozen['grade'],
        'subject': metadata['exam']['subject'],
        'source': source_description(metadata),
        'source_url': metadata['source']['url'],
        'meta_data': {
            'id': record['id'],
            'previous_schema_version': record['schema_version'],
            **metadata,
            'img_urls': image_paths,
        },
    }


def read_collection(path):
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream]


def file_in(folder, relative_path, directory):
    parts = relative_path.split('/')
    windows_path = PureWindowsPath(relative_path)
    require(
        '\\' not in relative_path and not windows_path.drive and not windows_path.root
        and PurePosixPath(relative_path).parts[:1] == (directory,)
        and all(part not in {'', '.', '..'} for part in parts),
        f'Invalid package path: {relative_path}',
    )
    result = folder.joinpath(*parts)
    require(result.resolve().is_relative_to(folder), f'Path leaves the package: {relative_path}')
    return result


def copy_verified(source, stage, relative_path, digest, directory):
    original = file_in(source, relative_path, directory)
    target = file_in(stage, relative_path, directory)
    target.parent.mkdir(parents=True, exist_ok=True)
    copyfile(original, target)
    require(engine.file_sha256(target) == digest, f'File digest mismatch: {relative_path}')
    return target


def validate_questions(path, records, old_records, frozen_by_id, image_hashes):
    on_disk = read_collection(path)
    require(on_disk == records, 'JSONL serialization changed the records')
    for result, original in zip(on_disk, old_records, strict=True):
        metadata = result['meta_data']
        identifier = metadata['id']
        frozen = frozen_by_id[identifier]
        require(tuple(result) == FIELDS, f'{identifier}: template fields differ')
        require(result['question_type'] == 'single_choice'
                and all(isinstance(result[key], str) and result[key].strip()
                        for key in ('question', 'subject', 'source')),
                f'{identifier}: invalid required text')
        require(type(result['grade']) is int and result['grade'] in {7, 8, 9},
                f'{identifier}: invalid grade')
        choices = result['choices']
        require(set(choices) == set('ABCD') and all(isinstance(v, str) and v.strip() for v in choices.values())
                and len(result['answers']) == 1 and result['answers'][0] in choices,
                f'{identifier}: invalid choices or answer')
        require(identifier == original['id'] and result['answers'] == [frozen['answer']]
                and all(result[key] == original[key] for key in FIELDS[:5]),
                f'{identifier}: question, image or answer differs')
        url = result['source_url']
        require(url == original['metadata']['source']['url'] and
                (url is None if frozen['source_type'] == 'variant' else isinstance(url, str) and url.strip()),
                f'{identifier}: invalid source link')
        require(all(metadata[key] == value for key, value in original['metadata'].items()),
                f'{identifier}: source, family, split or other metadata differs')
        paths = metadata['img_urls']
        require(paths == list(dict.fromkeys(asset['path'] for asset in metadata['assets']))
                and all(item in image_hashes for item in paths)
                and (result['img_url'] in paths if paths else result['img_url'] is None),
                f'{identifier}: image paths differ')


def export(source, output):
    source, output = source.resolve(), output.resolve()
    require(output != source and not output.is_relative_to(source),
            'Choose an output directory outside the previous submission')
    require(tuple(engine.read_json(COLLECTION_TEMPLATE)) == FIELDS, 'Unexpected collection template')
    manifest = engine.read_json(source / 'manifest.json')
    old_path = source / 'questions.jsonl'
    require(engine.file_sha256(old_path) == manifest['questions']['sha256'],
            'Previous submission questions SHA-256 mismatch')
    old_records = read_collection(old_path)
    frozen, frozen_by_id, inputs, splits, frozen_manifest = frozen_source(DATA)
    require(manifest['source_questions_sha256'] == frozen_manifest['questions_sha256']
            and [row['id'] for row in old_records] == [row['id'] for row in frozen],
            'Previous submission and frozen dataset differ')
    require(len(frozen) == 1800 and Counter(row['source_type'] for row in frozen) == {'public': 1500, 'variant': 300},
            'Unexpected frozen dataset size')
    images = manifest['images']['sha256_by_path']
    validate_export(source, old_records, inputs, engine.read_json(TEMPLATE), images)
    records = [convert_record(row, frozen_by_id[row['id']]) for row in old_records]

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.edumath-collection-', dir=output.parent) as temporary:
        stage = Path(temporary).resolve() / 'package'
        stage.mkdir()
        for path, digest in images.items():
            copy_verified(source, stage, path, digest, 'images')
        for name in ('dev', 'test', 'debug'):
            entry = manifest['splits'][name]
            path = copy_verified(source, stage, entry['path'], entry['sha256'], 'splits')
            require(path.read_text(encoding='utf-8').splitlines() == splits[name]
                    and len(splits[name]) == entry['count'], f'{name}: split membership differs')

        question_file = stage / 'questions.jsonl'
        with question_file.open('w', encoding='utf-8', newline='\n') as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n')
        validate_questions(question_file, records, old_records, frozen_by_id, images)

        result = {
            'dataset': manifest['dataset'],
            'template': COLLECTION_TEMPLATE.relative_to(ROOT).as_posix(),
            'template_sha256': engine.file_sha256(COLLECTION_TEMPLATE),
            'source_version': manifest['source_version'],
            'source_questions_sha256': manifest['source_questions_sha256'],
            'previous_submission_sha256': manifest['questions']['sha256'],
            'questions': {**manifest['questions'], 'sha256': engine.file_sha256(question_file)},
            'top_level_fields': list(FIELDS),
            'question_kinds': manifest['question_kinds'],
            'acquisition_origins': manifest['acquisition_origins'],
            'splits': manifest['splits'],
            'images': {**manifest['images'],
                       'multiple_images_questions': sum(len(r['meta_data']['img_urls']) > 1 for r in records)},
        }
        engine.write_json(stage / 'manifest.json', result)
        if output.exists():
            require(output.is_dir(), f'Submission destination is not a directory: {output}')
            expected = {p.relative_to(stage): engine.file_sha256(p) for p in stage.rglob('*') if p.is_file()}
            actual = {p.relative_to(output): engine.file_sha256(p) for p in output.rglob('*') if p.is_file()}
            require(actual == expected, f'Existing files differ. Choose another --output: {output}')
        else:
            stage.rename(output)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=OUTPUT)
    parser.add_argument('--output', type=Path, default=COLLECTION_OUTPUT)
    args = parser.parse_args()
    result = export(args.source, args.output)
    print(json.dumps({key: value for key, value in result.items() if key != 'images'}, ensure_ascii=False))
