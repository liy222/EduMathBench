from argparse import Namespace
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import local_teammate_run as teammate  # noqa: E402

CATALOG = ROOT / "config/class_eval/models_catalog.json"
PRESETS = {
    "base_a100": ["qwen3.5-9b", "qwen2.5-7b-instruct"],
    "self_a100_part1": ["qwen2.5-vl-7b", "internvl3-8b"],
    "self_a100_part2": ["glm-4.1v-9b-thinking", "gemma-3-12b-it", "deepseek-r1-distill-qwen-7b"],
    "heavy_g4": ["qwen3.5-27b"],
    "heavy_a100_fp8": ["qwen3.5-27b-fp8"],
    "teammate_small": ["qwen3.5-0.8b", "qwen3.5-2b", "qwen3.5-4b"],
}


def run_script(script, *args, token=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env.pop("HF_TOKEN", None)
    if token is not None:
        env["HF_TOKEN"] = token
    result = subprocess.run(
        [sys.executable, f"scripts/{script}.py", *args, "--json"],
        cwd=ROOT, env=env, text=True, encoding="utf-8", capture_output=True, timeout=15,
    )
    return result.returncode, json.loads(result.stdout)


@contextmanager
def mock_ollama(models):
    messages = []

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            messages.append((self.path, None))
            if self.path == "/api/tags":
                self.reply({"models": [{"name": model} for model in models]})
            else:
                self.send_error(404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            messages.append((self.path, body))
            if self.path == "/v1/chat/completions":
                self.reply({"choices": [{"message": {"content": "A"}}]})
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", messages
        finally:
            server.shutdown()
            thread.join()


class LocalTeammateRunTests(unittest.TestCase):
    def run_with_dataset(self, input_relative_path, answer_name, member, model=None):
        dataset = ROOT / "class_data"
        inputs = dataset / input_relative_path
        answers = dataset / "answers" / answer_name
        args = Namespace(
            member=member, input_file=inputs, answers_file=None, dataset_root=None,
            model=model, limit=5, concurrency=0, skip_pull=True, use_modelscope=False,
        )
        catalog = CATALOG.read_text(encoding="utf-8")
        with (
            patch.object(Path, "read_text", return_value=catalog),
            patch.object(Path, "is_file", autospec=True, side_effect=lambda path: path in {inputs, answers}),
            patch.object(Path, "is_dir", autospec=True, side_effect=lambda path: path == dataset),
            patch.object(Path, "read_bytes", return_value=b'{"id":"test"}\n'),
            patch.object(Path, "mkdir"),
            patch.object(Path, "write_text") as write_config,
            patch.object(teammate.shutil, "which", return_value="ollama"),
            patch.object(teammate.subprocess, "run") as run_process,
            patch.object(teammate, "score_and_bundle", return_value=dataset / "bundle.zip") as bundle,
            patch("builtins.print"),
        ):
            teammate.run(args)
        config = json.loads(write_config.call_args.args[0])
        eval_command = run_process.call_args.args[0]
        score_answers = bundle.call_args.args[1]
        return config, eval_command, score_answers

    def test_shard_infers_dataset_root_and_answers(self):
        _, command, answers = self.run_with_dataset(
            "inputs/shards/shard_01_of_03_inputs.jsonl", "class_all_answers.jsonl", member=1,
        )
        self.assertEqual(command[1], "scripts/class_eval_engine.py")
        self.assertEqual(Path(command[command.index("--dataset-root") + 1]), ROOT / "class_data")
        self.assertEqual(answers, ROOT / "class_data/answers/class_all_answers.jsonl")

    def test_request_extra_preserves_member_defaults_for_custom_tags(self):
        for member, tag, expected in (
            (5, "deepseek-r1:7b", {}),
            (1, "qwen3.5:0.8b", teammate.NON_THINKING),
        ):
            for override in (None, "edumathbench-gguf"):
                with self.subTest(member=member, override=override):
                    config, _, _ = self.run_with_dataset(
                        "inputs/debug_inputs.jsonl", "debug_answers.jsonl", member, override,
                    )
                    self.assertEqual(config["backend"]["model"], override or tag)
                    self.assertEqual(config["backend"]["request_extra"], expected)


class DeployPreflightTests(unittest.TestCase):
    def colab(self, queue, vram, *args, token=None):
        return run_script("preflight_colab_models", "--queue", queue, "--vram-gb", str(vram),
                          "--offline", *args, token=token)

    def test_catalog(self):
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        self.assertEqual(catalog["queue_presets"], PRESETS)
        self.assertEqual(set(catalog["models"]), {key for queue in PRESETS.values() for key in queue})
        types = {"gated": bool, "colab_queue_preset": str, "ollama_tag": (str, type(None)),
                 "modelscope_gguf_hint": (str, type(None)), "ollama_request_extra": dict,
                 "estimated_items_per_hour_l4": int, "estimated_items_per_hour_a100": int}
        for key, spec in catalog["models"].items():
            with self.subTest(model=key):
                for field, kind in types.items():
                    self.assertIn(field, spec)
                    self.assertIsInstance(spec[field], kind)
                self.assertIs(spec["gated"], key == "gemma-3-12b-it")
                self.assertIn(spec["colab_queue_preset"], set(PRESETS) - {"heavy_a100_fp8"})
                if key.startswith("qwen3.5-"):
                    self.assertEqual(spec["ollama_request_extra"], {
                        "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
                    })

    def test_notebook(self):
        notebook = json.loads((ROOT / "notebooks/colab_vllm_eval.ipynb").read_text(encoding="utf-8"))
        self.assertEqual(notebook["nbformat"], 4)
        self.assertIsInstance(notebook["metadata"], dict)
        sources = []
        ids = set()
        for cell in notebook["cells"]:
            self.assertIsInstance(cell["metadata"], dict)
            self.assertNotIn(cell["id"], ids)
            ids.add(cell["id"])
            source = "".join(cell["source"])
            if cell["cell_type"] == "code":
                self.assertIsNone(cell["execution_count"])
                self.assertEqual(cell["outputs"], [])
                compile(source, cell["id"], "exec")
                sources.append(source)
        code = "\n".join(sources)
        for marker in (
            '--limit-mm-per-prompt", \'{"image": 6, "video": 0}\'',
            "hf_transfer", 'os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"',
            "preflight_colab_models.py", "runtime.unassign()", "queue_status.json",
        ):
            self.assertIn(marker, code)
        self.assertLess(code.index("preflight_colab_models.py"), code.index('"vllm", "serve"'))

    def test_vram_and_warn_only(self):
        code, report = self.colab("heavy_g4", 40)
        self.assertNotEqual(code, 0)
        self.assertFalse(report["ok"])
        self.assertIn("qwen3.5-27b-fp8", report["models"][0]["errors"][0])
        code, report = self.colab("heavy_g4", 40, "--warn-only")
        self.assertEqual(code, 0)
        self.assertFalse(report["ok"])

    def test_missing_offline_token(self):
        code, report = self.colab("gemma-3-12b-it", 40)
        self.assertNotEqual(code, 0)
        self.assertIn("HF_TOKEN", report["models"][0]["errors"][0])

    def test_present_offline_token(self):
        code, report = self.colab("gemma-3-12b-it", 40, token="offline-test-token")
        self.assertEqual(code, 0)
        self.assertTrue(report["ok"])
        self.assertNotIn("offline-test-token", json.dumps(report))

    def test_cu_totals(self):
        code, report = self.colab("base_a100", 40, "--num-items", "15000")
        self.assertEqual(code, 0)
        hours = sum(15000 / row["items_per_hour"] for row in report["models"])
        self.assertTrue(math.isclose(report["total_hours"], hours))
        self.assertAlmostEqual(report["total_cu"], hours * 6.5)
        code, report = self.colab("heavy_g4", 96)
        self.assertEqual(code, 0)
        self.assertAlmostEqual(report["total_cu"], report["total_hours"] * 10)

    def ollama(self, url, *args):
        return run_script("local_ollama_preflight", "--base-url", url, "--model", "qwen3.5:0.8b",
                          "--timeout", "2", "--min-free-gb", "0", *args)

    def test_ollama_text_and_valid_png(self):
        with mock_ollama(["qwen3.5:0.8b"]) as (url, requests):
            code, report = self.ollama(url)
        self.assertEqual(code, 0)
        self.assertTrue(report["ok"])
        self.assertEqual([url for url, _ in requests],
                         ["/api/tags", "/v1/chat/completions", "/v1/chat/completions"])
        self.assertIsInstance(requests[1][1]["messages"][0]["content"], str)
        for _, payload in requests[1:]:
            self.assertEqual(payload["temperature"], 0)
            self.assertEqual(payload["max_tokens"], 128)
            self.assertEqual(payload["reasoning_effort"], "none")
            self.assertIs(payload["chat_template_kwargs"]["enable_thinking"], False)
        image = requests[2][1]["messages"][0]["content"][1]["image_url"]["url"]
        prefix, data = image.split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        png = base64.b64decode(data, validate=True)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        chunks = {}
        pos = 8
        while pos < len(png):
            length, kind = struct.unpack_from(">I4s", png, pos)
            content = png[pos + 8:pos + 8 + length]
            self.assertEqual(zlib.crc32(kind + content), struct.unpack_from(">I", png, pos + 8 + length)[0])
            chunks[kind] = content
            pos += 12 + length
        self.assertEqual(list(chunks), [b"IHDR", b"IDAT", b"IEND"])
        self.assertEqual(struct.unpack(">IIBBBBB", chunks[b"IHDR"]), (32, 32, 8, 2, 0, 0, 0))
        self.assertEqual(zlib.decompress(chunks[b"IDAT"]), (b"\x00" + b"\xff" * 96) * 32)

    def test_ollama_text_only(self):
        with mock_ollama(["qwen3.5:0.8b"]) as (url, requests):
            code, report = self.ollama(url, "--no-vision")
        self.assertEqual(code, 0)
        self.assertTrue(report["ok"])
        self.assertEqual(len(requests), 2)

    def test_ollama_model_not_pulled(self):
        with mock_ollama(["qwen3.5:2b"]) as (url, requests):
            code, report = self.ollama(url)
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][-1]["name"], "model")
        self.assertEqual(requests, [("/api/tags", None)])

    def test_ollama_service_not_running(self):
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            code, report = self.ollama(f"http://127.0.0.1:{unused.getsockname()[1]}")
        self.assertEqual(code, 1)
        self.assertEqual(report["checks"][-1]["name"], "service")


if __name__ == "__main__":
    unittest.main()
