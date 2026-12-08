"""Validate a Colab model queue and estimate its compute budget."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import urllib.error
import urllib.parse
import urllib.request

CATALOG = Path("config/class_eval/models_catalog.json")
RATES = {"T4": 0.0, "L4": 2.5, "A100": 6.5, "G4": 10.0}
FIELDS = {
    "hf_id": str, "role": str, "params_b": (int, float), "supports_images": bool,
    "min_vram_gb": (int, float), "recommended_gpu": str, "max_model_len": int,
    "max_output_tokens": int, "concurrency_t4": int, "concurrency_a100": int,
    "vllm_extra_args": list, "non_thinking_request_extra": dict, "gated": bool,
    "colab_queue_preset": str, "ollama_tag": (str, type(None)),
    "modelscope_gguf_hint": (str, type(None)), "ollama_request_extra": dict,
    "estimated_items_per_hour_l4": int, "estimated_items_per_hour_a100": int,
}


def resolve_queue(catalog, selection):
    models = catalog["models"]
    keys = catalog["queue_presets"].get(selection)
    if keys is None:
        keys = [key.strip() for key in selection.split(",")]
    if not isinstance(keys, list) or not keys or any(not isinstance(key, str) for key in keys):
        raise ValueError("队列须为非空模型列表。")
    if len(keys) != len(set(keys)):
        raise ValueError("队列含重复模型。")
    for key in keys:
        if key not in models:
            raise ValueError(f"未知模型键 {key!r}。")
        spec = models[key]
        if not isinstance(spec, dict):
            raise ValueError(f"{key} 的模型配置须为对象。")
        for field, kind in FIELDS.items():
            allowed = kind if isinstance(kind, tuple) else (kind,)
            if type(spec.get(field)) not in allowed or field not in spec:
                raise ValueError(f"{key} 的字段 {field} 缺失或类型错误。")
        for field in ("params_b", "min_vram_gb", "max_model_len", "max_output_tokens",
                      "concurrency_t4", "concurrency_a100", "estimated_items_per_hour_a100"):
            if not math.isfinite(spec[field]) or spec[field] <= 0:
                raise ValueError(f"{key} 的字段 {field} 须为正数。")
        if spec["estimated_items_per_hour_l4"] < 0 or not spec["hf_id"].strip():
            raise ValueError(f"{key} 的 L4 吞吐量或 HF 模型 ID 无效。")
    return keys


def detect_gpu():
    try:
        output = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=8, stderr=subprocess.DEVNULL,
        )
        name, memory = output.splitlines()[0].rsplit(",", 1)
        return name.strip(), int(memory) / 1024
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return "", None


def gpu_tier(name, vram, keys):
    for tier, markers in (("G4", ("G4", "RTX PRO 6000")), ("A100", ("A100", "H100")),
                          ("L4", ("L4",)), ("T4", ("T4",))):
        if any(marker in name.upper() for marker in markers):
            return tier
    if vram is None:
        if "qwen3.5-27b" in keys:
            return "G4"
        return "A100" if any(key not in ("qwen3.5-0.8b", "qwen3.5-2b", "qwen3.5-4b") for key in keys) else "L4"
    return "G4" if vram >= 85 else "A100" if vram >= 36 else "L4" if vram >= 20 else "T4"


def check_token(spec, offline):
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        return "缺少 HF_TOKEN。请同意模型协议，并在 Colab Secrets 中启用同名密钥。"
    if offline:
        return None
    hf_id = urllib.parse.quote(spec["hf_id"], safe="/")
    request = urllib.request.Request(
        f"https://huggingface.co/api/models/{hf_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            if response.status == 200:
                return None
            return f"Hugging Face 模型 API 返回 HTTP {response.status}。"
    except urllib.error.HTTPError as exc:
        return f"Hugging Face 模型 API 返回 HTTP {exc.code}。请检查密钥权限和模型协议。"
    except (OSError, ValueError):
        return "Hugging Face 模型 API 请求失败。请检查网络和密钥格式。"


def make_report(catalog, selection, vram, count, offline, gpu_name=""):
    keys = resolve_queue(catalog, selection)
    tier = gpu_tier(gpu_name, vram, keys)
    rows = []
    for key in keys:
        spec = catalog["models"][key]
        warnings = []
        errors = []
        if vram is None:
            warnings.append("未读取到 GPU 显存。可以用 --vram-gb 指定。")
        elif vram < spec["min_vram_gb"]:
            errors.append(
                f"显存不足（{vram:.1f} < {spec['min_vram_gb']} GB）。"
                f"请换用 {spec['recommended_gpu']}。"
                + (" 若有至少 36 GB，可选 qwen3.5-27b-fp8。" if key == "qwen3.5-27b" else "")
            )
        if spec["gated"]:
            error = check_token(spec, offline)
            if error:
                errors.append(error)
        short_rate = spec["estimated_items_per_hour_l4"]
        rate = short_rate if tier in ("T4", "L4") else spec["estimated_items_per_hour_a100"]
        if tier == "T4":
            rate //= 2
        hours = count / rate if rate and not (vram is not None and vram < spec["min_vram_gb"]) else None
        rows.append(dict(model=key, min_vram_gb=spec["min_vram_gb"], items_per_hour=rate if hours is not None else None,
                         hours=hours, cu=hours * RATES[tier] if hours is not None else None,
                         warnings=warnings, errors=errors))
    complete = all(row["hours"] is not None for row in rows)
    return dict(gpu=tier, gpu_name=gpu_name, vram_gb=vram, num_items_per_model=count,
                cu_per_hour=RATES[tier], models=rows,
                total_hours=sum(row["hours"] for row in rows) if complete else None,
                total_cu=sum(row["cu"] for row in rows) if complete else None,
                ok=not any(row["errors"] for row in rows))


def formatted(value):
    return "不可估算" if value is None else f"{value:.2f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--queue", required=True)
    parser.add_argument("--vram-gb", type=float)
    parser.add_argument("--gpu-name", default="", help="可指定实际卡型，避免仅按显存推断费率。")
    parser.add_argument("--num-items", type=int, default=15000)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--warn-only", action="store_true")
    args = parser.parse_args()
    try:
        if args.num_items <= 0 or (args.vram_gb is not None and
                                   (not math.isfinite(args.vram_gb) or args.vram_gb <= 0)):
            raise ValueError("题数和显存须为正数。")
        gpu_name, vram = detect_gpu() if args.vram_gb is None else ("", args.vram_gb)
        catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
        report = make_report(catalog, args.queue, vram, args.num_items, args.offline, args.gpu_name or gpu_name)
    except (OSError, KeyError, AttributeError, TypeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"预检失败 {exc}")
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"预算卡型 {report['gpu']} | 每模型 {args.num_items} 题 | {report['cu_per_hour']} CU/小时")
        print("模型 | 最低显存 GB | 小时 | CU | 状态")
        for row in report["models"]:
            status = "；".join(row["errors"] + row["warnings"]) or "通过"
            print(f"{row['model']} | {row['min_vram_gb']} | {formatted(row['hours'])} | {formatted(row['cu'])} | {status}")
        print(f"队列合计 {formatted(report['total_hours'])} 小时，预计 {formatted(report['total_cu'])} CU。")
        print("估算仅含推理。G4 使用 A100 吞吐参考，T4 使用 L4 吞吐的一半及免费额度假设。")
    return 0 if report["ok"] or args.warn_only else 1


if __name__ == "__main__":
    raise SystemExit(main())
