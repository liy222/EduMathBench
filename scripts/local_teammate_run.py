"""Shared implementation for the Windows and Unix teammate launchers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from class_eval_bundle import score_and_bundle
from local_ollama_preflight import NON_THINKING

ROOT = Path(__file__).resolve().parents[1]
DEBUG_ROOT = Path("data/benchmark_web_v0.4_text")
MEMBERS = {
    1: ("qwen3.5-0.8b", 1, "eval/m1-qwen35-0.8b"),
    2: ("qwen3.5-2b", 2, "eval/m2-qwen35-2b"),
    3: ("qwen3.5-4b", 1, "eval/m3-qwen35-4b"),
    4: ("qwen2.5-vl-7b", 1, "eval/m4-qwen25-vl-7b"),
    5: ("deepseek-r1-distill-qwen-7b", 1, "eval/m5-deepseek-r1-7b"),
    6: ("qwen3.5-0.8b", 1, "eval/m6-verify-and-audit"),
}


def choose_member():
    while True:
        value = input("请输入组员编号（1–6） ").strip()
        if value in {"1", "2", "3", "4", "5", "6"}:
            return int(value)


def run(args):
    member = args.member or choose_member()
    key, default_concurrency, branch = MEMBERS[member]
    models = json.loads(Path("config/class_eval/models_catalog.json").read_text(encoding="utf-8"))["models"]
    model = args.model or models[key]["ollama_tag"]
    aliases = {spec["ollama_tag"]: spec for spec in models.values() if spec["ollama_tag"]}
    spec = aliases.get(model.removesuffix(":latest"), models[key])
    vision = spec["supports_images"]
    concurrency = args.concurrency or default_concurrency

    inputs = (args.input_file or DEBUG_ROOT / "inputs/debug_inputs.jsonl").resolve()
    default_root = inputs.parent.parent.parent if inputs.parent.name == "shards" else inputs.parent.parent
    root = (args.dataset_root or default_root).resolve()
    answers = args.answers_file
    if answers is None:
        name = "class_all_answers.jsonl" if inputs.name.startswith("shard_") else inputs.name.replace("_inputs.jsonl", "_answers.jsonl")
        candidate = root / "answers" / name
        if name != inputs.name and candidate.is_file():
            answers = candidate
    if not inputs.is_file() or not root.is_dir() or (answers is not None and not answers.is_file()):
        raise ValueError("输入、数据集根目录或指定答案文件不存在。请检查路径。")
    if answers is not None:
        answers = answers.resolve()

    request_extra = spec["ollama_request_extra"]
    backend = {
        "type": "openai-compatible", "base_url": "http://127.0.0.1:11434/v1",
        "model": model, "supports_images": vision, "minimum_image_dimension": 32,
        "temperature": 0, "max_output_tokens": spec["max_output_tokens"],
        "timeout_seconds": 240, "max_retries": 2, "retry_backoff_seconds": 2,
        "request_extra": dict(NON_THINKING if request_extra is None else request_extra),
    }
    config = {"backend": backend}
    identity = hashlib.sha256(json.dumps({
        "input_sha256": hashlib.sha256(inputs.read_bytes()).hexdigest(),
        "dataset_root": str(root), "backend": backend,
    }, sort_keys=True).encode()).hexdigest()[:16]
    slug = re.sub(r"[^a-zA-Z0-9.-]+", "-", model).strip(".-")[:60] or "model"
    out = Path(os.environ.get("EDUMATHBENCH_OUT_ROOT") or "runs/class_eval") / f"m{member}-{slug}-{identity}"
    print(f"成员 {member} | 模型 {model} | 并发 {concurrency} | 上限 {args.limit or '全量'}", flush=True)
    print(f"输入 {inputs}\n数据根目录 {root}\n答案 {answers or '未找到匹配文件'}\n输出 {out.resolve()}", flush=True)

    ollama = shutil.which("ollama")
    if ollama is None:
        raise ValueError("找不到 ollama 命令。请安装 Ollama 并重开终端。")
    if args.use_modelscope:
        print("魔搭 GGUF 优先使用 Q8_0，显存不足用 Q4_K_M。")
        print("GGUF 导入后，使用 --model 指定本地标签并加 --skip-pull。")
        if not args.skip_pull:
            source = os.environ.get("EDUMATHBENCH_MODELSCOPE_SOURCE", "").strip()
            if not source:
                raise ValueError("请将 EDUMATHBENCH_MODELSCOPE_SOURCE 设为可供 ollama pull 使用的镜像标签，或先导入 GGUF。")
            subprocess.run([ollama, "pull", source], check=True)
            if source != model:
                subprocess.run([ollama, "cp", source, model], check=True)
    elif not args.skip_pull:
        subprocess.run([ollama, "pull", model], check=True)

    preflight = [sys.executable, "scripts/local_ollama_preflight.py", "--model", model]
    if not vision:
        preflight.append("--no-vision")
    subprocess.run(preflight, check=True)
    out.mkdir(parents=True, exist_ok=True)
    cfg_path = out / "run_config.json"
    cfg_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    command = [
        sys.executable, "scripts/class_eval_engine.py", "--input-file", str(inputs),
        "--dataset-root", str(root), "--config", str(cfg_path), "--out-dir", str(out),
        "--concurrency", str(concurrency), "--retry-failed",
    ]
    if args.limit:
        command.extend(["--limit", str(args.limit)])
    subprocess.run(command, check=True)
    bundle = score_and_bundle(out, answers)
    print(f"提交包 {bundle.resolve()}")
    print(f"检查运行摘要和判分覆盖后，解压提交包，在 GitHub 网页上传到分支 {branch} 并发起 PR。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--member", type=int, choices=range(1, 7))
    parser.add_argument("--input-file", type=Path)
    parser.add_argument("--answers-file", type=Path)
    parser.add_argument("--dataset-root", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--concurrency", type=int, default=0)
    parser.add_argument("--skip-pull", action="store_true")
    parser.add_argument("--use-modelscope", action="store_true")
    args = parser.parse_args()
    if args.limit < 0 or args.concurrency < 0:
        parser.error("题数上限和并发须为非负整数。")
    os.chdir(ROOT)
    try:
        run(args)
    except (ValueError, OSError, EOFError, subprocess.CalledProcessError) as exc:
        print(f"运行失败 {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
