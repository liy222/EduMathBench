"""Zero-network checks for cohort selection, gated execution, and report math."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import eval_engine as engine
import formal_eval_v04 as campaign
import formal_report_v04 as summary


class FrozenCohortTests(unittest.TestCase):
    def test_real_population_reproduces_frozen_sample(self):
        all_items, _ = engine.load_dataset(campaign.DATA, 'test')
        sample = campaign.paired_selection(list(reversed(all_items)))
        self.assertEqual(len(sample), 300)
        self.assertEqual(sum(campaign.flags(q)[0] for q in sample), 60)
        self.assertEqual(sum(campaign.flags(q)[1] for q in sample), 77)

    def test_subsets_are_strict_for_run_and_score(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            items = [dict(id=i, kind='public', split='dev', question='question', options=dict.fromkeys('ABCD', 'option'), image_assets=[])
                     for i in ('one', 'two')]
            inp = p / 'inputs/dev_inputs.jsonl'
            gold = p / 'answers/dev_answers.jsonl'
            for path, rows in ((inp, items), (gold, [dict(id=i, answer='A') for i in ('one', 'two')])):
                engine.atomic_write(path, b''.join(engine.json_bytes(r) + b'\n' for r in rows))
            sha = engine.file_sha256(inp)
            engine.write_json(p / 'manifest.json', {'inputs': {'dev': {'path': 'inputs/dev_inputs.jsonl', 'sha256': sha}},
                'answers': {'dev': {'path': 'answers/dev_answers.jsonl', 'sha256': engine.file_sha256(gold)}}})
            selection = p / 'selected.json'
            engine.write_json(selection, {'split': 'dev', 'input_sha256': sha, 'ids': ['two']})
            cfg = {'data_root': str(p), 'split': 'dev', 'selection': {'path': str(selection), 'sha256': engine.file_sha256(selection)},
                   'prompt_version': 'emb-choice-v2'}
            with patch.object(engine, 'load_answers', side_effect=AssertionError('run read answers')), patch.object(engine, 'call_openai', side_effect=AssertionError('network')):
                outcome = engine.execute_run(cfg, p / 'run')
            self.assertEqual(outcome['completed_count'], 1)
            self.assertEqual(engine.read_jsonl(p / 'run/predictions.jsonl')[0]['id'], 'two')
            detail = engine.read_json(p / 'run/items' / engine.item_filename('two'))
            self.assertEqual(detail['raw_request']['messages'][0]['content'], engine.PROMPTS['emb-choice-v2'])
            self.assertNotIn('A-D', detail['raw_request']['messages'][0]['content'])
            self.assertEqual(engine.score_run(p / 'run')['overall']['total'], 1)
            with self.assertRaisesRegex(engine.EvaluationError, 'Resume refused'):
                engine.execute_run({**cfg, 'prompt_version': 'emb-choice-v1'}, p / 'run', resume=True)
            engine.write_json(selection, {'split': 'dev', 'input_sha256': sha, 'ids': ['one', 'one']})
            with self.assertRaisesRegex(engine.EvaluationError, 'selection manifest'):
                engine.score_run(p / 'run')
            cfg['selection']['sha256'] = engine.file_sha256(selection)
            with self.assertRaisesRegex(engine.EvaluationError, 'duplicate IDs'):
                engine.execute_run(cfg, p / 'invalid')
            engine.write_json(selection, {'split': 'test', 'input_sha256': sha, 'ids': ['two']})
            cfg['selection']['sha256'] = engine.file_sha256(selection)
            with self.assertRaisesRegex(engine.EvaluationError, 'verified input split'):
                engine.execute_run(cfg, p / 'invalid')

    def test_generic_test_allow_flag_does_not_unlock_formal_configs(self):
        with patch.object(engine, 'load_dataset', side_effect=AssertionError('must fail before reading the data')):
            with self.assertRaisesRegex(engine.EvaluationError, 'campaign release gate'):
                engine.execute_run({'split': 'test', 'formal_release_required': True}, Path('unused'), allow_test=True)

    def test_campaign_does_not_release_with_missing_precheck_or_low_budget(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(campaign, 'RUNS', Path(tmp)), \
                patch.object(campaign, 'verify_lock', return_value={'allocated_request_caps': 11487}), \
                patch.object(campaign, 'run_stage', side_effect=AssertionError('network')):
            with self.assertRaisesRegex(engine.EvaluationError, 'approved total'):
                campaign.release(11000)
            with self.assertRaisesRegex(engine.EvaluationError, 'No passed precheck'):
                campaign.release(11500)


class ReportTests(unittest.TestCase):
    def test_pair_flip_and_family_cluster_accounting(self):
        rows = [{'id': i, 'family_id': f} for i, f in (('a', 'family-1'), ('b', 'family-1'), ('c', 'family-2'), ('d', 'family-3'))]
        answers = dict.fromkeys('abcd', 'A')
        right = {'status': 'ok', 'attempted': True, 'answer': 'A'}
        wrong = {'status': 'parse_failure', 'attempted': True}
        c, buckets = summary.pair_contrast(rows, {'a': wrong, 'b': wrong, 'c': right, 'd': right},
                                          {'a': right, 'b': right, 'c': wrong}, answers)
        self.assertEqual((c['matched'], c['wrong_to_right'], c['right_to_wrong']), (3, 2, 1))
        self.assertAlmostEqual(c['accuracy_delta'], 1/3)
        self.assertEqual(buckets, {'family-1': [2, 2], 'family-2': [-1, 1]})
        self.assertEqual(summary.confidence_interval(buckets, 50), summary.confidence_interval(buckets, 50))

    def test_distinguishes_missing_usage_from_zero(self):
        rows = [{'attempts': [{}, {'raw_response': {'usage': {'completion_tokens_details': {'reasoning_tokens': 0}}}}]}]
        result = summary.usage_summary(rows)
        self.assertIsNone(result['prompt_tokens']['sum_known'])
        self.assertEqual(result['reasoning_tokens'], {'sum_known': 0, 'known': 1, 'unknown': 1})

    def test_request_comparison_enforces_same_content_and_sampling(self):
        off = {'messages': [{'role': 'user', 'content': 'fixture'}], 'temperature': 0.6, 'enable_thinking': False}
        self.assertTrue(summary.matching_requests('qwen3.8-flash', off, {**off, 'enable_thinking': True}))
        self.assertFalse(summary.matching_requests('qwen3.8-flash', off, {**off, 'temperature': 0.7}))
        self.assertFalse(summary.matching_requests('qwen3.8-flash', off, {**off, 'messages': []}))
        self.assertTrue(summary.matching_requests('deepseek-flash', off, {k: v for k, v in off.items() if k != 'temperature'}))


if __name__ == '__main__':
    unittest.main()
