"""Check a local Ollama installation using minimal text and vision requests."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib

NON_THINKING = {
    "reasoning_effort": "none",
    "chat_template_kwargs": {"enable_thinking": False},
}


def white_png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0)
    pixels = (b"\x00" + b"\xff" * 32 * 3) * 32
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def fetch(url, timeout, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("响应必须为 JSON 对象")
    return result


def probe(base, model, timeout, vision):
    if vision:
        data = base64.b64encode(white_png()).decode("ascii")
        content = [
            {"type": "text", "text": "图片是什么颜色？A 白色，B 黑色。只回答选项字母。"},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
        ]
    else:
        content = "1+1 等于多少？A 2，B 3。只回答选项字母。"
    start = time.perf_counter()
    response = fetch(base + "/v1/chat/completions", timeout, {
        "model": model, "messages": [{"role": "user", "content": content}],
        "temperature": 0, "max_tokens": 128, **NON_THINKING,
    })
    seconds = time.perf_counter() - start
    choice = response["choices"][0]
    message = choice["message"]
    answer = message.get("content")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("模型无正文输出，请检查是否把 128 个输出 token 都用于推理。")
    thinking = message.get("reasoning_content") or message.get("reasoning") or message.get("thinking")
    warning = bool(thinking or "<think" in answer.lower() or len(answer) > 80)
    return seconds, warning


def check(base_url, model, vision, timeout, min_free):
    checks = []

    def add(name, status, message, fix="", **details):
        checks.append(dict(name=name, status=status, message=message, fix=fix, **details))

    supported = sys.version_info >= (3, 10)
    add("python", "PASS" if supported else "FAIL", f"Python {sys.version.split()[0]}", "安装 Python 3.12 后执行 python --version。")
    current = Path.cwd()
    free = shutil.disk_usage(current).free / 1024**3
    fix = r"PowerShell 执行 [Environment]::SetEnvironmentVariable('OLLAMA_MODELS','D:\ollama_models','User')，重启 Ollama。"
    add("disk", "PASS" if free >= min_free else "WARN", f"当前盘剩余 {free:.2f} GiB，阈值 {min_free:g} GiB。", fix)
    system_drive = Path((os.environ.get("SystemDrive") or "C:") + "\\")
    if sys.platform == "win32" and current.drive.lower() != system_drive.drive.lower() and system_drive.is_dir():
        system_free = shutil.disk_usage(system_drive).free / 1024**3
        if system_free < min_free:
            add("system_disk", "WARN", f"系统盘剩余 {system_free:.2f} GiB。", fix)

    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    try:
        models = fetch(base + "/api/tags", timeout)["models"]
        if not isinstance(models, list) or any(not isinstance(entry, dict) for entry in models):
            raise ValueError("模型列表格式无效")
    except (OSError, ValueError, KeyError) as exc:
        add("service", "FAIL", f"Ollama 服务不可用（{exc}）。", "另开终端运行 ollama serve。")
        return checks
    add("service", "PASS", "/api/tags 返回模型列表。")
    tag = model if ":" in model.rsplit("/", 1)[-1] else model + ":latest"
    if not any(tag in (entry.get("name"), entry.get("model")) for entry in models):
        add("model", "FAIL", f"本地未找到 {model}。", f'运行 ollama pull "{model}"，再运行 ollama list。')
        return checks
    add("model", "PASS", f"已找到 {model}。")
    for name in ("text", "vision") if vision else ("text",):
        try:
            seconds, warning = probe(base, model, timeout, name == "vision")
            note = "，观察到思考字段或较长正文" if warning else ""
            add(name, "WARN" if warning else "PASS", f"HTTP 200，收到正文，用时 {seconds:.2f} 秒{note}。",
                "检查模型的思考设置，并在配置中记录实际行为。" if warning else "", seconds=seconds)
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            fix = "运行 ollama list 核对标签，升级 Ollama 并重试。"
            if name == "vision":
                fix += f' 纯文任务可用 python scripts/local_ollama_preflight.py --model "{model}" --no-vision。'
            add(name, "FAIL", f"探测失败（{exc}）。", fix)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", required=True)
    vision = parser.add_mutually_exclusive_group()
    vision.add_argument("--expect-vision", dest="vision", action="store_true", default=True)
    vision.add_argument("--no-vision", dest="vision", action="store_false")
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--min-free-gb", type=float, default=5.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if (not math.isfinite(args.timeout) or args.timeout <= 0 or
            not math.isfinite(args.min_free_gb) or args.min_free_gb < 0):
        parser.error("超时须为正数，磁盘阈值须为非负数。")
    checks = check(args.base_url, args.model, args.vision, args.timeout, args.min_free_gb)
    ok = all(row["status"] != "FAIL" for row in checks)
    if args.json:
        print(json.dumps(dict(ok=ok, checks=checks), ensure_ascii=False))
    else:
        for row in checks:
            print(f"{row['status']:4} {row['name']}  {row['message']}")
            if row["status"] != "PASS" and row["fix"]:
                print(f"     {row['fix']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
