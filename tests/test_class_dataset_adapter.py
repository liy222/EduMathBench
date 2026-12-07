import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import class_dataset_adapter as adapter  # noqa: E402


class TestClassDatasetAdapter(unittest.TestCase):
    def _write_png(self, path: Path, payload: bytes = b"\x89PNG\r\n\x1a\nfakeimg") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    def test_four_question_types_blind_split_and_sharding(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "raw_class" / "group_alpha"
            src.mkdir(parents=True)
            self._write_png(src / "images" / "fig1.png", b"\x89PNG\r\n\x1a\nfig1")

            records = [
                {
                    "question_type": "single_choice",
                    "question": "计算 1+1 = ? ![图1](images/fig1.png)",
                    "img_url": "images/fig1.png",
                    "choices": {"A": "1", "B": "2", "C": "3", "D": "4"},
                    "answers": ["B"],
                    "grade": 7,
                    "subject": "数学",
                    "source": "模拟卷",
                    "source_url": None,
                    "meta_data": {"group_name": "第一组", "explanation": "绝不能进盲测输入"},
                },
                {
                    "question_type": "multiple_choice",
                    "question": "以下哪些是质数？",
                    "img_url": None,
                    "choices": {"A": "2", "B": "4", "C": "5", "D": "9"},
                    "answers": ["C", "A"],
                    "grade": 8,
                    "subject": "数学",
                    "source": "模拟卷",
                    "source_url": None,
                    "meta_data": {"group_name": "第一组"},
                },
                {
                    "question_type": "fill_blank",
                    "question": "方程 x^2=4 的解为 ____。",
                    "img_url": None,
                    "choices": {},
                    "answers": ["±2", "2或-2"],
                    "grade": 9,
                    "subject": "数学",
                    "source": "模拟卷",
                    "source_url": None,
                    "meta_data": {"group_name": "第一组"},
                },
                {
                    "question_type": "short_answer",
                    "question": "简述勾股定理的内容。",
                    "img_url": None,
                    "choices": {},
                    "answers": ["直角三角形两直角边平方和等于斜边平方"],
                    "grade": 8,
                    "subject": "数学",
                    "source": "模拟卷",
                    "source_url": None,
                    "meta_data": {"group_name": "第一组"},
                },
                # Invalid record: answer not in choices -> must be quarantined
                {
                    "question_type": "single_choice",
                    "question": "坏题",
                    "img_url": None,
                    "choices": {"A": "1", "B": "2"},
                    "answers": ["Z"],
                    "grade": 7,
                    "subject": "数学",
                    "source": "模拟卷",
                    "meta_data": {"group_name": "第一组"},
                },
            ]
            (src / "questions.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
                encoding="utf-8",
            )

            out = base / "adapted"
            audit = adapter.adapt_dataset([base / "raw_class"], out, num_shards=2)
            self.assertEqual(audit["total_valid_items"], 4)
            self.assertEqual(audit["total_invalid_items"], 1)
            self.assertEqual(audit["unique_images"], 1)
            self.assertEqual(audit["by_modality"], {"纯文字": 3, "带图": 1})

            inputs = [json.loads(ln) for ln in (out / "inputs" / "class_all_inputs.jsonl").read_text(encoding="utf-8").splitlines()]
            answers = [json.loads(ln) for ln in (out / "answers" / "class_all_answers.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(inputs), 4)
            self.assertEqual(len(answers), 4)
            for item in inputs:
                self.assertFalse(adapter.FORBIDDEN_INPUT_KEYS.intersection(item))
            # Multi-choice answers normalized & sorted
            mc = [a for a in answers if a["question_type"] == "multiple_choice"][0]
            self.assertEqual(mc["answers"], ["A", "C"])

            # Shards cover all 4 items with zero overlap
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(len(manifest["inputs"]["shards"]), 2)
            shard_ids = []
            for s in manifest["inputs"]["shards"]:
                rows = [json.loads(ln) for ln in (out / s["path"]).read_text(encoding="utf-8").splitlines()]
                shard_ids.extend(r["id"] for r in rows)
            self.assertEqual(sorted(shard_ids), sorted(i["id"] for i in inputs))

    def test_v1_template_and_unsafe_image_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "v1_group"
            src.mkdir()
            bad = {
                "schema_version": "1.0.0",
                "id": "q_bad_path",
                "question_type": "single_choice",
                "question": "非法路径测试",
                "choices": {"A": "1", "B": "2"},
                "answers": ["A"],
                "img_url": "../secret.png",
                "metadata": {"exam": {"subject": "物理", "grade": 10}},
            }
            (src / "questions.jsonl").write_text(json.dumps(bad, ensure_ascii=False) + "\n", encoding="utf-8")
            audit = adapter.adapt_dataset([src], base / "out")
            self.assertEqual(audit["total_valid_items"], 0)
            self.assertEqual(audit["total_invalid_items"], 1)
            self.assertIn("missing_or_unsafe_image", audit["invalid_reasons"])


if __name__ == "__main__":
    unittest.main()
