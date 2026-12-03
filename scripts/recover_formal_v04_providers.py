"""Prepare GLM image repairs and resume two paused formal evaluation workers."""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import os
from pathlib import Path
import re
import time

import eval_engine as engine
from eval_credentials import load_project_env
import formal_eval_v04_16384 as campaign

GLM = 'glm-5.3-flash'
KIMI = 'kimi-k3'
DOUBAO = 'doubao-seed-2.1-lite'
RECOVERIES = {
    GLM: {'id': 'EMB-P-WEB2-TIKU-3288674', 'http_status': 400, 'minimum_image_dimension': 64},
    KIMI: {'id': 'EMB-P-WEB2-TIKU-3896295', 'http_status': 429},
}
DOUBAO_RECOVERY = {'id': 'HC-G9-25572206-HARBIN', 'http_status': 403}
REPAIR = campaign.RUNS / 'recovery_padding64'


def stage_root(model):
    return campaign.RUNS / 'test_main' / model


def prepare_images():
    from PIL import Image

    config = engine.read_json(campaign.CONFIG / 'test_main' / f'{GLM}.json')
    folder = stage_root(GLM)
    ledger = engine.read_jsonl(folder / 'predictions.jsonl')
    done = {r['id'] for r in ledger}
    limit = RECOVERIES[GLM]['minimum_image_dimension']
    retry = RECOVERIES[GLM]['id']
    images = []
    items, _ = engine.load_dataset(campaign.previous.DATA, config['split'])
    for item in items:
        if item['id'] != retry and item['id'] in done:
            continue
        evidence = []
        blocks, error, message = engine.image_content(item, campaign.previous.DATA, True,
                                                     minimum_dimension=limit, processing_evidence=evidence)
        if error:
            raise engine.EvaluationError(f'{item["id"]}: {message}')
        blobs = [b for b in blocks if b['type'] == 'image_url']
        for record, blob in zip(evidence, blobs, strict=True):
            if record['operation'] != 'white_padding':
                continue
            path = REPAIR / 'images' / (record['derived_sha256'] + '.png')
            data = base64.b64decode(blob['image_url']['url'].split(',', 1)[1], validate=True)
            with Image.open(campaign.previous.DATA / record['path']) as source, Image.open(BytesIO(data)) as derived:
                x, y = record['padding']['left'], record['padding']['top']
                clip = derived.crop((x, y, x + source.width, y + source.height))
                if clip.tobytes() != source.convert(derived.mode).tobytes():
                    raise engine.EvaluationError('Padding unexpectedly altered the original image area')
                if min(derived.size) < limit:
                    raise engine.EvaluationError('Derived image does not meet the requested short edge')
            if not path.exists():
                engine.atomic_write(path, data)
            if engine.file_sha256(path) != record['derived_sha256']:
                raise engine.EvaluationError('Derived image hash mismatch')
            images.append({'id': item['id'], 'output': path.relative_to(campaign.ROOT).as_posix(), **record})
    summary = {'minimum_image_dimension': limit, 'images': images,
               'unique_images': len({r['derived_sha256'] for r in images}),
               'affected_questions': len({r['id'] for r in images}), 'external_requests': 0}
    if not any(row['id'] == retry and row['derived_dimensions'] == [225, 64] for row in images):
        raise engine.EvaluationError('Expected GLM paused figure did not get padded')
    engine.write_json(REPAIR / 'image_manifest.json', summary)
    return {k: v for k, v in summary.items() if k != 'images'}


def resume_provider(model, recovery=None):
    folder = stage_root(model)
    config = engine.read_json(campaign.CONFIG / 'test_main' / f'{model}.json')
    return engine.execute_run(config, folder, resume=True, allow_test=True, formal_release=True,
                              provider_recovery=RECOVERIES[model] if recovery is None else recovery)


def load_verified_launch():
    campaign.verify()
    launch = engine.read_json(campaign.RUNS / 'formal_launch.json')
    if launch['protocol_sha256'] != engine.file_sha256(campaign.CONFIG / 'protocol.json'):
        raise engine.EvaluationError('Formal launch does not match the frozen protocol')
    load_project_env()
    return launch


def run():
    launch = load_verified_launch()
    with engine.run_lock(REPAIR):
        manifest = engine.read_json(REPAIR / 'image_manifest.json')
        if manifest['minimum_image_dimension'] != RECOVERIES[GLM]['minimum_image_dimension']:
            raise engine.EvaluationError('Missing GLM image repair preparation')
        results = {}
        with ThreadPoolExecutor(max_workers=2) as workers:
            jobs = {name: workers.submit(resume_provider, name) for name in RECOVERIES}
            for name, job in jobs.items():
                try:
                    results[name] = job.result()
                except engine.EvaluationError as exc:
                    results[name] = {'error': str(exc)}
                    print(f'{name}: {exc}', flush=True)
        engine.write_json(REPAIR / 'worker_results.json', results)
        if any('error' in v for v in results.values()):
            return 1
        # Join the original controller before it is safe to aggregate or start stage two.
        lock = campaign.RUNS / 'controller' / '.run.lock'
        while lock.is_file():
            time.sleep(15)
        write = campaign.run(launch['approved_total'], resume=True)
        return int(write.get('complete') is False)


def run_doubao():
    """Restart only Doubao after the user settled its overdue balance."""
    load_verified_launch()
    folder = stage_root(DOUBAO)
    archived = engine.read_json(folder / 'items' / engine.item_filename(DOUBAO_RECOVERY['id']))
    attempts = archived['attempts']
    response = attempts[-1].get('raw_response') or {}
    stored = engine.read_json(folder / 'run.json').get('provider_recovery', {})
    if stored.get('request') != DOUBAO_RECOVERY and (
            attempts[-1].get('http_status') != 403
            or not isinstance(response, dict)
            or (response.get('error') or {}).get('code') != 'AccountOverdueError'):
        raise engine.EvaluationError('Doubao item does not match the archived overdue-balance failure')
    result = resume_provider(DOUBAO, DOUBAO_RECOVERY)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return int(result['budget_unrun_count'] != 0)


if __name__ == '__main__':
    os.chdir(campaign.ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run', 'run-doubao'))
    args = parser.parse_args()
    if args.action == 'prepare':
        print(json.dumps(prepare_images(), ensure_ascii=False))
    elif args.action == 'run-doubao':
        raise SystemExit(run_doubao())
    else:
        raise SystemExit(run())
