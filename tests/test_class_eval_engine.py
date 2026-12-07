import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import class_dataset_adapter as adapter  # noqa: E402
import class_eval_engine as engine  # noqa: E402
import class_scorer as scorer  # noqa: E402
import merge_eval_shards as merger  # noqa: E402


class TestClassEvalEngineAndScorer(unittest.TestCase):
    def test_parsers_all_four_question_types(self) -> None:
        r1 = engine.parse_typed_answer("single_choice", "<think>1+1=2</think>\n最终答案：B", ["A", "B", "C", "D"])
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r1["answer"], "B")

        r2 = engine.parse_typed_answer("multiple_choice", "分析略。\n最终答案：C, A", ["A", "B", "C", "D"])
        self.assertEqual(r2["status"], "ok")
        self.assertEqual(r2["answer"], ["A", "C"])

        r2_bad = engine.parse_typed_answer("multiple_choice", "最终答案：A, Z", ["A", "B", "C", "D"])
        self.assertEqual(r2_bad["status"], "parse_failure")

        r3 = engine.parse_typed_answer("fill_blank", "解得 x = ±2\n最终答案：\\boxed{±2}")
        self.assertEqual(r3["status"], "ok")
        self.assertEqual(r3["answer"], "±2")

        r4 = engine.parse_typed_answer("short_answer", "根据定理。\n最终答案：直角三角形斜边平方等于两直角边平方和")
        self.assertEqual(r4["status"], "ok")
        self.assertIn("直角三角形", r4["answer"])

    def test_bleu1_and_normalization(self) -> None:
        self.assertEqual(scorer.normalize_text_answer(" $x = 1$ "), "x=1")
        self.assertEqual(scorer.compute_bleu1("直角三角形", ["直角三角形"]), 1.0)
        b_partial = scorer.compute_bleu1("直角", ["直角三角形"])
        self.assertGreater(b_partial, 0.0)
        self.assertLess(b_partial, 1.0)

    def test_end_to_end_sharded_mock_eval_merge_and_score(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            raw_dir = base / "raw" / "grp1"
            raw_dir.mkdir(parents=True)
            records = [
                {
                    "question_type": "single_choice",
                    "question": "1+1=?",
                    "img_url": None,
                    "choices": {"A": "2", "B": "3"},
                    "answers": ["A"],
                    "grade": 7,
                    "subject": "数学",
                    "source": "测试",
                    "meta_data": {"group_name": "第一组"},
                },
                {
                    "question_type": "multiple_choice",
                    "question": "选质数",
                    "img_url": None,
                    "choices": {"A": "2", "B": "3", "C": "4"},
                    "answers": ["A", "B"],
                    "grade": 7,
                    "subject": "数学",
                    "source": "测试",
                    "meta_data": {"group_name": "第一组"},
                },
                {
                    "question_type": "fill_blank",
                    "question": "1+1=___",
                    "img_url": None,
                    "choices": {},
                    "answers": ["2"],
                    "grade": 7,
                    "subject": "数学",
                    "source": "测试",
                    "meta_data": {"group_name": "第一组"},
                },
                {
                    "question_type": "short_answer",
                    "question": "写结论",
                    "img_url": None,
                    "choices": {},
                    "answers": ["模拟结论"],
                    "grade": 7,
                    "subject": "语文",
                    "source": "测试",
                    "meta_data": {"group_name": "第二组"},
                },
            ]
            (raw_dir / "questions.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                encoding="utf-8",
            )
            adapted = base / "adapted"
            adapter.adapt_dataset([base / "raw"], adapted, num_shards=2)

            cfg = {"backend": {"type": "mock", "model": "mock-qwen35-test", "supports_images": True}}
            s1_out = base / "run_s1"
            s2_out = base / "run_s2"
            engine.run_class_eval(
                input_file=adapted / "inputs" / "shards" / "shard_01_of_02_inputs.jsonl",
                dataset_root=adapted,
                out_dir=s1_out,
                config=cfg,
                concurrency=2,
            )
            # Re-run shard 1 to verify resume skips all completed items
            sum_resume = engine.run_class_eval(
                input_file=adapted / "inputs" / "shards" / "shard_01_of_02_inputs.jsonl",
                dataset_root=adapted,
                out_dir=s1_out,
                config=cfg,
                concurrency=2,
            )
            self.assertEqual(sum_resume["newly_executed_items"], 0)
            self.assertEqual(sum_resume["resumed_items"], 2)

            engine.run_class_eval(
                input_file=adapted / "inputs" / "shards" / "shard_02_of_02_inputs.jsonl",
                dataset_root=adapted,
                out_dir=s2_out,
                config=cfg,
                concurrency=2,
            )

            merged_dir = base / "merged"
            m = merger.merge_shards([s1_out, s2_out], adapted / "inputs" / "class_all_inputs.jsonl", merged_dir)
            self.assertTrue(m["complete"])
            self.assertEqual(m["merged_items"], 4)

            rep = scorer.score_predictions(
                merged_dir / "predictions.jsonl",
                adapted / "answers" / "class_all_answers.jsonl",
                merged_dir,
            )
            self.assertEqual(rep["overall"]["total"], 4)
            self.assertEqual(rep["overall"]["correct"], 4)
            self.assertEqual(rep["overall"]["accuracy"], 1.0)
            self.assertTrue((merged_dir / "by_dimension.csv").is_file())
            self.assertTrue((merged_dir / "spot_check_sample.csv").is_file())


if __name__ == "__main__":
    unittest.main()
