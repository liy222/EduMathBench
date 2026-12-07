#!/usr/bin/env python3
"""High-concurrency, answer-blind multi-type evaluation engine for whole-class datasets.

Supports:
- single_choice, multiple_choice, fill_blank, short_answer
- Pure text and Base64 multimodal image inputs (reusing eval_engine image padding)
- Local vLLM / Ollama OpenAI-compatible servers (high concurrency continuous batching)
- Mock backend for deterministic offline testing
- Atomic per-item checkpointing and zero-loss resume after Colab/Kaggle disconnects
"""
from __future__ import annotations

import argparse
import concurrent.futures
import copy
import hashlib
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import eval_engine as base_eval  # noqa: E402

FORBIDDEN_INPUT_KEYS = {
    "answer", "answers", "correct_answer", "gold", "gold_answer",
    "answer_key", "answer_slots", "solution", "explanation", "analysis",
    "scoring_rubric",
}

TYPE_PROMPTS: dict[str, str] = {
    "single_choice": (
        "请先简要说明解题依据。最后一行以“最终答案：”开头，冒号后只写一个大写选项字母"
        "（例如 A、B、C 或 D）。不要附加选项内容、解释、标点或第二个字母。"
    ),
    "multiple_choice": (
        "本题为多项选择题，可能有多个正确选项。请先简要说明解题依据。最后一行以“最终答案：”开头，"
        "冒号后只写全部正确的大写选项字母，按字母顺序连续写出或用英文逗号分隔（例如 AC 或 A,C），不要附带多余说明。"
    ),
    "fill_blank": (
        "本题为填空题。请先简要推导，最后一行以“最终答案：”开头，冒号后只写最终结果"
        "（若有多个空，按题干顺序用中文分号“；”隔开）。不要在最后一行附加解释性文字。"
    ),
    "short_answer": (
        "本题为简答题。请准确、简洁作答，并在最后一行以“最终答案：”开头总结核心结论。"
    ),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def safe_item_filename(item_id: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", item_id).strip("_")[:64] or "item"
    digest = hashlib.sha256(item_id.encode("utf-8")).hexdigest()[:12]
    return f"{slug}__{digest}.json"


def normalize_input_item(raw: dict[str, Any]) -> dict[str, Any]:
    """Accept both class-adapted items and legacy v0.4_text input items."""
    item_id = raw.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        raise ValueError("Input item missing nonempty id")
    leaked = FORBIDDEN_INPUT_KEYS.intersection(raw)
    if leaked:
        raise ValueError(f"Blind-eval violation: forbidden keys {sorted(leaked)} found in {item_id}")

    question = raw.get("question")
    if not isinstance(question, str) or not question.strip():
        raise ValueError(f"Missing question in {item_id}")

    choices = raw.get("choices") if "choices" in raw else raw.get("options", {})
    if choices is None:
        choices = {}
    if not isinstance(choices, dict):
        raise ValueError(f"Invalid choices/options in {item_id}")
    norm_choices = {str(k).strip().upper(): str(v).strip() for k, v in choices.items()}

    qtype = raw.get("question_type")
    if not qtype:
        qtype = "single_choice" if norm_choices else "fill_blank"
    if qtype not in TYPE_PROMPTS:
        raise ValueError(f"Unsupported question_type {qtype!r} in {item_id}")

    assets = raw.get("image_assets") or []
    if not isinstance(assets, list):
        raise ValueError(f"image_assets must be a list in {item_id}")

    return {
        "id": item_id.strip(),
        "group": raw.get("group") or raw.get("source") or "default",
        "question_type": qtype,
        "question": question.strip(),
        "choices": norm_choices,
        "subject": raw.get("subject") or "未知",
        "grade": raw.get("grade"),
        "source": raw.get("source") or "",
        "difficulty": raw.get("difficulty"),
        "has_images": bool(assets),
        "image_assets": assets,
    }


def load_blind_inputs(input_file: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, ln in enumerate(input_file.read_text(encoding="utf-8-sig").splitlines(), 1):
        stripped = ln.strip()
        if not stripped:
            continue
        rec = normalize_input_item(json.loads(stripped))
        if rec["id"] in seen:
            raise ValueError(f"Duplicate id {rec['id']} at line {line_no}")
        seen.add(rec["id"])
        items.append(rec)
    return items


def _strip_boxed(s: str) -> str:
    s = s.strip()
    m = re.fullmatch(r"\\boxed\s*\{(.*)\}", s, re.S)
    if m:
        return m.group(1).strip()
    return s


def parse_typed_answer(
    question_type: str,
    content: str,
    valid_choices: list[str] | None = None,
    refusal: str | None = None,
) -> dict[str, Any]:
    """Conservative answer parser supporting single_choice, multiple_choice, fill_blank, short_answer."""
    if refusal:
        return {"status": "refusal", "answer": None, "reason": "provider_refusal"}
    if not isinstance(content, str) or not content.strip():
        return {"status": "parse_failure", "answer": None, "reason": "empty_response"}

    text = unicodedata.normalize("NFKC", content).strip()
    # Strip <think>...</think> tags if an open reasoning model includes inline think tags
    cleaned_no_think = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I).strip()
    work_text = cleaned_no_think if cleaned_no_think else text

    allowed = set(c.upper() for c in (valid_choices or ["A", "B", "C", "D"]))
    marker_re = re.compile(r"(?:最终答案|最后答案|最终选择|final\s+answer)[*`_]*\s*[:：=]?\s*", re.I)
    markers = list(marker_re.finditer(work_text))

    if question_type == "single_choice":
        if markers:
            extracted = []
            for idx, m in enumerate(markers):
                end = markers[idx + 1].start() if idx + 1 < len(markers) else len(work_text)
                tail = work_text[m.end():end].strip()
                first_line = tail.splitlines()[0].strip() if tail.splitlines() else ""
                field = _strip_boxed(first_line)
                field = re.sub(r"[\s*`_$\[\](){}]", "", field)
                hit = re.fullmatch(r"(?:为|是)?(?:选项)?([A-Z])(?:选项)?[。.！!．;；]*", field, re.I)
                if not hit or hit.group(1).upper() not in allowed:
                    return {"status": "parse_failure", "answer": None, "reason": "invalid_single_choice"}
                extracted.append(hit.group(1).upper())
            if len(set(extracted)) != 1:
                return {"status": "parse_failure", "answer": None, "reason": "conflicting_final_answers"}
            return {"status": "ok", "answer": extracted[0], "reason": "explicit_final_answer"}

        stripped = re.sub(r"\s+", "", _strip_boxed(work_text)).strip("*`$[](){}。.！!．")
        if re.fullmatch(r"[A-Z]", stripped, re.I) and stripped.upper() in allowed:
            return {"status": "ok", "answer": stripped.upper(), "reason": "standalone_answer"}
        m_single = re.fullmatch(r"(?:答案|选择|选项|answer)\s*[:：]?\s*([A-Z])\s*[。.！!]?", work_text, re.I)
        if m_single and m_single.group(1).upper() in allowed:
            return {"status": "ok", "answer": m_single.group(1).upper(), "reason": "single_labelled_answer"}
        return {"status": "parse_failure", "answer": None, "reason": "missing_unique_final_answer"}

    if question_type == "multiple_choice":
        def parse_choice_set(raw_field: str) -> list[str] | None:
            field = _strip_boxed(raw_field)
            field = re.sub(r"(?:为|是|选项)", "", field)
            field = re.sub(r"[\s*`_$\[\](){},，、;；与和及&+。.！!]+", "", field)
            if not field or not re.fullmatch(r"[A-Z]+", field, re.I):
                return None
            letters = sorted(set(field.upper()))
            if not letters or any(ch not in allowed for ch in letters):
                return None
            return letters

        if markers:
            sets = []
            for idx, m in enumerate(markers):
                end = markers[idx + 1].start() if idx + 1 < len(markers) else len(work_text)
                tail = work_text[m.end():end].strip()
                first_line = tail.splitlines()[0].strip() if tail.splitlines() else ""
                parsed = parse_choice_set(first_line)
                if not parsed:
                    return {"status": "parse_failure", "answer": None, "reason": "invalid_multiple_choice"}
                sets.append(tuple(parsed))
            if len(set(sets)) != 1:
                return {"status": "parse_failure", "answer": None, "reason": "conflicting_final_answers"}
            return {"status": "ok", "answer": list(sets[0]), "reason": "explicit_final_answer"}

        parsed_standalone = parse_choice_set(work_text)
        if parsed_standalone:
            return {"status": "ok", "answer": parsed_standalone, "reason": "standalone_answer"}
        return {"status": "parse_failure", "answer": None, "reason": "missing_multiple_choice_answer"}

    # fill_blank or short_answer
    if markers:
        last_m = markers[-1]
        tail = work_text[last_m.end():].strip()
        if question_type == "fill_blank":
            first_line = tail.splitlines()[0].strip() if tail.splitlines() else ""
            ans = _strip_boxed(first_line).strip("`*")
        else:
            ans = tail.strip()
        if ans:
            return {"status": "ok", "answer": ans, "reason": "explicit_final_answer"}
        return {"status": "parse_failure", "answer": None, "reason": "empty_marked_answer"}

    # Fallback for fill_blank/short_answer: last non-empty line or full short text
    lines = [ln.strip() for ln in work_text.splitlines() if ln.strip()]
    if not lines:
        return {"status": "parse_failure", "answer": None, "reason": "empty_response"}
    if question_type == "fill_blank":
        ans = _strip_boxed(lines[-1]).strip("`*")
        return {"status": "ok", "answer": ans, "reason": "fallback_last_line"}
    return {"status": "ok", "answer": work_text, "reason": "fallback_full_text"}


def build_image_blocks(
    item: dict[str, Any],
    dataset_root: Path,
    *,
    supports_images: bool,
    min_dim: int = 32,
) -> tuple[list[dict[str, Any]], str | None]:
    assets = item.get("image_assets") or []
    if not assets:
        return [], None
    if not supports_images:
        return [], "unsupported_image"
    blocks: list[dict[str, Any]] = []
    for asset in assets:
        rel = asset.get("path")
        if not isinstance(rel, str):
            return [], "invalid_image"
        img_path = (dataset_root / rel).resolve()
        if not img_path.is_file():
            return [], "missing_image"
        try:
            # Reuse battle-tested padding/data-URL builder from eval_engine
            block = base_eval.image_content(
                dataset_root,
                {"path": rel, "sha256": asset.get("sha256") or base_eval.file_sha256(img_path)},
                minimum_dimension=min_dim,
            )
            blocks.append(block)
        except Exception:
            return [], "invalid_image"
    return blocks, None


def build_messages(item: dict[str, Any], image_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sys_prompt = TYPE_PROMPTS[item["question_type"]]
    user_text = item["question"]
    if item["choices"]:
        opts = "\n".join(f"{k}. {item['choices'][k]}" for k in sorted(item["choices"]))
        user_text = f"{user_text}\n\n{opts}"
    content: Any = [{"type": "text", "text": user_text}, *image_blocks] if image_blocks else user_text
    return [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": content},
    ]


def call_openai_compat(
    payload: dict[str, Any],
    *,
    base_url: str,
    api_key: str,
    timeout_seconds: float,
    max_retries: int,
    retry_backoff: float,
) -> tuple[str, dict[str, Any] | None, str | None, float]:
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key or 'EMPTY'}",
    }
    t0 = time.perf_counter()
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            elapsed = time.perf_counter() - t0
            data = json.loads(raw)
            return "ok", data, None, elapsed
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
            last_err = f"HTTP {exc.code}: {err_body}"
            if exc.code in {408, 429, 500, 502, 503, 504} and attempt < max_retries:
                time.sleep(retry_backoff * (attempt + 1))
                continue
            return "api_error", None, last_err, time.perf_counter() - t0
        except (TimeoutError, OSError, urllib.error.URLError) as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(retry_backoff * (attempt + 1))
                continue
            status = "timeout" if "timed out" in last_err.lower() else "transport_error"
            return status, None, last_err, time.perf_counter() - t0
        except json.JSONDecodeError as exc:
            return "invalid_response", None, str(exc), time.perf_counter() - t0
    return "transport_error", None, last_err, time.perf_counter() - t0


def call_mock_backend(item: dict[str, Any], default_map: dict[str, str] | None = None) -> tuple[str, dict[str, Any], None, float]:
    default_map = default_map or {}
    qtype = item["question_type"]
    if qtype in default_map:
        text = default_map[qtype]
    elif qtype == "single_choice":
        first_key = sorted(item["choices"])[0] if item["choices"] else "A"
        text = f"测试模拟作答。\n最终答案：{first_key}"
    elif qtype == "multiple_choice":
        keys = sorted(item["choices"])[:2]
        text = f"测试模拟多选。\n最终答案：{','.join(keys)}"
    elif qtype == "fill_blank":
        text = "测试模拟填空。\n最终答案：2"
    else:
        text = "测试模拟简答。\n最终答案：模拟结论"
    resp = {
        "id": "mock-resp",
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 64, "completion_tokens": 16, "total_tokens": 80},
    }
    return "ok", resp, None, 0.002


def extract_text_and_usage(resp: dict[str, Any]) -> tuple[str, str | None, str | None, dict[str, Any]]:
    choices = resp.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return "", None, None, {}
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "\n".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    content_str = str(content) if content is not None else ""
    refusal = msg.get("refusal")
    finish = choices[0].get("finish_reason")
    usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
    return content_str, (str(refusal) if refusal else None), (str(finish) if finish else None), usage


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 4)


def run_class_eval(
    *,
    input_file: Path,
    dataset_root: Path,
    out_dir: Path,
    config: dict[str, Any],
    concurrency: int = 16,
    limit: int | None = None,
    retry_failed: bool = False,
    flush_every: int = 25,
) -> dict[str, Any]:
    out_dir = out_dir.resolve()
    items_dir = out_dir / "items"
    items_dir.mkdir(parents=True, exist_ok=True)

    all_items = load_blind_inputs(input_file)
    if limit is not None and limit > 0:
        all_items = all_items[:limit]

    backend = config.get("backend") or {}
    backend_type = backend.get("type", "openai-compatible")
    model_name = str(backend.get("model") or config.get("model_name") or "unknown-model")
    supports_images = bool(backend.get("supports_images", True))
    min_dim = int(backend.get("minimum_image_dimension", 32))
    temperature = backend.get("temperature", 0)
    max_tokens = int(backend.get("max_output_tokens", 2048))
    timeout_s = float(backend.get("timeout_seconds", 180))
    max_retries = int(backend.get("max_retries", 2))
    retry_backoff = float(backend.get("retry_backoff_seconds", 2.0))
    base_url = str(backend.get("base_url") or "http://127.0.0.1:8000/v1")
    api_key_env = backend.get("api_key_env")
    api_key = os.environ.get(str(api_key_env), "EMPTY") if api_key_env else "EMPTY"
    request_extra = copy.deepcopy(backend.get("request_extra") or {})

    # Load existing completed records for seamless resume
    results: dict[str, dict[str, Any]] = {}
    pending: list[dict[str, Any]] = []
    retryable_statuses = {"timeout", "transport_error", "api_error", "invalid_response"}

    for item in all_items:
        p = items_dir / safe_item_filename(item["id"])
        if p.exists():
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
                if retry_failed and rec.get("status") in retryable_statuses:
                    pending.append(item)
                else:
                    results[item["id"]] = rec
                continue
            except Exception:
                pass
        pending.append(item)

    lock = threading.Lock()
    done_counter = 0
    t_start = time.perf_counter()

    def write_predictions_snapshot() -> None:
        ordered = [results[it["id"]] for it in all_items if it["id"] in results]
        tmp = out_dir / "predictions.jsonl.tmp"
        tmp.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in ordered) + ("\n" if ordered else ""),
            encoding="utf-8",
        )
        os.replace(tmp, out_dir / "predictions.jsonl")

    def process_one(item: dict[str, Any]) -> dict[str, Any]:
        image_blocks, img_skip = build_image_blocks(
            item, dataset_root, supports_images=supports_images, min_dim=min_dim
        )
        if img_skip:
            rec = {
                "id": item["id"],
                "question_type": item["question_type"],
                "model": model_name,
                "status": img_skip,
                "answer": None,
                "reason": img_skip,
                "latency_seconds": 0.0,
                "usage": {},
                "finish_reason": None,
                "raw_content_preview": "",
                "timestamp": utc_now(),
            }
        else:
            messages = build_messages(item, image_blocks)
            payload: dict[str, Any] = {
                "model": model_name,
                "messages": messages,
                "max_tokens": max_tokens,
            }
            if temperature is not None:
                payload["temperature"] = temperature
            payload.update(request_extra)

            if backend_type == "mock":
                req_status, resp_data, err, elapsed = call_mock_backend(item, backend.get("mock_answers"))
            else:
                req_status, resp_data, err, elapsed = call_openai_compat(
                    payload,
                    base_url=base_url,
                    api_key=api_key,
                    timeout_seconds=timeout_s,
                    max_retries=max_retries,
                    retry_backoff=retry_backoff,
                )

            if req_status != "ok" or not resp_data:
                rec = {
                    "id": item["id"],
                    "question_type": item["question_type"],
                    "model": model_name,
                    "status": req_status,
                    "answer": None,
                    "reason": err or req_status,
                    "latency_seconds": round(elapsed, 4),
                    "usage": {},
                    "finish_reason": None,
                    "raw_content_preview": "",
                    "timestamp": utc_now(),
                }
            else:
                content, refusal, finish, usage = extract_text_and_usage(resp_data)
                parsed = parse_typed_answer(
                    item["question_type"],
                    content,
                    valid_choices=list(item["choices"].keys()),
                    refusal=refusal,
                )
                rec = {
                    "id": item["id"],
                    "question_type": item["question_type"],
                    "model": model_name,
                    "status": parsed["status"],
                    "answer": parsed["answer"],
                    "reason": parsed["reason"],
                    "latency_seconds": round(elapsed, 4),
                    "usage": usage,
                    "finish_reason": finish,
                    "raw_content_preview": content[:800],
                    "timestamp": utc_now(),
                }

        item_path = items_dir / safe_item_filename(item["id"])
        tmp_path = item_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, item_path)
        return rec

    if pending:
        workers = max(1, min(concurrency, len(pending)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            future_map = {ex.submit(process_one, it): it["id"] for it in pending}
            for fut in concurrent.futures.as_completed(future_map):
                rec = fut.result()
                with lock:
                    results[rec["id"]] = rec
                    done_counter += 1
                    if done_counter % flush_every == 0:
                        write_predictions_snapshot()
                        elapsed = time.perf_counter() - t_start
                        rate = done_counter / max(elapsed, 1e-6) * 60.0
                        print(
                            f"[{model_name}] progress {len(results)}/{len(all_items)} "
                            f"(new={done_counter}, {rate:.1f} items/min)",
                            flush=True,
                        )

    write_predictions_snapshot()

    ordered_results = [results[it["id"]] for it in all_items if it["id"] in results]
    status_counts: dict[str, int] = {}
    latencies: list[float] = []
    prompt_toks = 0
    comp_toks = 0
    for r in ordered_results:
        st = r["status"]
        status_counts[st] = status_counts.get(st, 0) + 1
        if r.get("latency_seconds", 0) > 0:
            latencies.append(float(r["latency_seconds"]))
        u = r.get("usage") or {}
        prompt_toks += int(u.get("prompt_tokens") or 0)
        comp_toks += int(u.get("completion_tokens") or 0)

    wall_s = time.perf_counter() - t_start
    summary = {
        "schema": "edumathbench-class-eval-run-v1",
        "finished_at": utc_now(),
        "model": model_name,
        "backend_type": backend_type,
        "synthetic": backend_type == "mock",
        "input_file": str(input_file),
        "input_sha256": base_eval.file_sha256(input_file),
        "total_items": len(all_items),
        "completed_items": len(ordered_results),
        "resumed_items": len(all_items) - len(pending),
        "newly_executed_items": len(pending),
        "concurrency": concurrency,
        "wall_seconds": round(wall_s, 2),
        "throughput_items_per_min": round((len(pending) / wall_s * 60.0), 2) if wall_s > 0 and pending else 0.0,
        "latency_median_seconds": percentile(latencies, 50),
        "latency_p95_seconds": percentile(latencies, 95),
        "prompt_tokens_total": prompt_toks,
        "completion_tokens_total": comp_toks,
        "total_tokens": prompt_toks + comp_toks,
        "status_counts": status_counts,
    }
    (out_dir / "run_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run high-concurrency answer-blind evaluation on adapted class inputs.")
    parser.add_argument("--input-file", required=True, help="Path to blind inputs JSONL (e.g., inputs/class_all_inputs.jsonl or a shard).")
    parser.add_argument("--dataset-root", help="Root directory for resolving relative image paths (default: parent of inputs/).")
    parser.add_argument("--config", required=True, help="Model evaluation JSON config.")
    parser.add_argument("--out-dir", required=True, help="Output directory for predictions.jsonl, items/, run_summary.json.")
    parser.add_argument("--concurrency", type=int, default=16, help="Concurrent requests for local vLLM batching (default: 16).")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on number of items for smoke testing.")
    parser.add_argument("--retry-failed", action="store_true", help="Retry prior timeout/transport/api error items when resuming.")
    args = parser.parse_args()

    input_path = Path(args.input_file).resolve()
    if args.dataset_root:
        ds_root = Path(args.dataset_root).resolve()
    else:
        # Infer dataset root above inputs/ or inputs/shards/
        ds_root = input_path.parent.parent.parent if input_path.parent.name == "shards" else input_path.parent.parent
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))

    summary = run_class_eval(
        input_file=input_path,
        dataset_root=ds_root,
        out_dir=Path(args.out_dir),
        config=cfg,
        concurrency=args.concurrency,
        limit=args.limit,
        retry_failed=args.retry_failed,
    )
    print(json.dumps({
        "model": summary["model"],
        "completed": summary["completed_items"],
        "total": summary["total_items"],
        "status_counts": summary["status_counts"],
        "throughput_items_per_min": summary["throughput_items_per_min"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
