#!/usr/bin/env python3
"""Universal class-dataset ingestion, validation, blind-split, and sharding adapter.

Supports:
1. Course 10-field template (数据集收集模板/question.simple.template.json)
2. Course v1.0.0 template (高考数据集_JSON模板/question.template.json)
3. Direct JSON/JSONL directories from multiple student groups

Produces strictly answer-blind inputs (inputs/class_all_inputs.jsonl) separated from
offline gold answers (answers/class_all_answers.jsonl), deduplicated image assets with
SHA-256 verification, optional N-way shards, and a cross-group quality audit report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_QUESTION_TYPES = {"single_choice", "multiple_choice", "fill_blank", "short_answer"}
MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
FORBIDDEN_INPUT_KEYS = {
    "answer", "answers", "correct_answer", "gold", "gold_answer",
    "answer_key", "answer_slots", "solution", "explanation", "analysis",
    "scoring_rubric",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_rel_path(base_dir: Path, raw_rel: str) -> Path | None:
    if not isinstance(raw_rel, str):
        return None
    cleaned = raw_rel.strip().replace("\\", "/")
    if not cleaned or cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        return None
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    candidate = (base_dir / Path(*parts)).resolve()
    try:
        candidate.relative_to(base_dir.resolve())
    except ValueError:
        return None
    return candidate


def slugify_group(name: str) -> str:
    text = unicodedata.normalize("NFKC", str(name or "unknown")).strip()
    slug = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]+", "_", text).strip("_")
    return slug or "group"


def load_records_from_file(path: Path) -> list[tuple[int, dict[str, Any]]]:
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        return []
    if path.suffix.lower() == ".jsonl":
        records = []
        for idx, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped:
                continue
            obj = json.loads(stripped)
            if not isinstance(obj, dict):
                raise ValueError(f"{path.name}:{idx} is not a JSON object")
            records.append((idx, obj))
        return records
    data = json.loads(text)
    if isinstance(data, list):
        out = []
        for idx, obj in enumerate(data, 1):
            if not isinstance(obj, dict):
                raise ValueError(f"{path.name}[{idx}] is not a JSON object")
            out.append((idx, obj))
        return out
    if isinstance(data, dict):
        return [(1, data)]
    raise ValueError(f"Unsupported JSON root in {path}")


def discover_source_files(inputs: list[Path]) -> list[tuple[str, Path, Path]]:
    """Return list of (group_name, data_file, base_dir_for_images)."""
    found: list[tuple[str, Path, Path]] = []
    skip_names = {"manifest.json", "public_export.json", "question.template.json", "question.simple.template.json"}
    for inp in inputs:
        inp = inp.resolve()
        if inp.is_file():
            group = inp.parent.name if inp.stem in {"questions", "all_questions"} else inp.stem
            found.append((group, inp, inp.parent))
            continue
        if not inp.is_dir():
            raise FileNotFoundError(f"Input path does not exist: {inp}")
        # Check direct files first; if none, recurse into immediate/nested group folders.
        candidates = sorted(
            p for p in inp.rglob("*")
            if p.is_file()
            and p.suffix.lower() in {".jsonl", ".json"}
            and p.name not in skip_names
            and "quarantine" not in p.parts
            and "reports" not in p.parts
        )
        # Prefer .jsonl over duplicate .json with identical stem in the same folder
        by_dir_stem: dict[tuple[Path, str], list[Path]] = defaultdict(list)
        for p in candidates:
            by_dir_stem[(p.parent, p.stem)].append(p)
        selected: list[Path] = []
        for paths in by_dir_stem.values():
            jsonl = [p for p in paths if p.suffix.lower() == ".jsonl"]
            selected.append(jsonl[0] if jsonl else paths[0])
        for p in sorted(selected):
            rel = p.relative_to(inp)
            group = rel.parts[0] if len(rel.parts) > 1 else inp.name
            found.append((group, p, p.parent))
    return found


def normalize_question_type(raw: Any, choices: dict[str, str], answers: list[str]) -> str | None:
    if isinstance(raw, str):
        key = raw.strip().lower().replace("-", "_").replace(" ", "_")
        alias = {
            "single_choice": "single_choice",
            "single": "single_choice",
            "mcq": "single_choice",
            "单选题": "single_choice",
            "单选": "single_choice",
            "multiple_choice": "multiple_choice",
            "multi_choice": "multiple_choice",
            "多选题": "multiple_choice",
            "多选": "multiple_choice",
            "fill_blank": "fill_blank",
            "fill_in_blank": "fill_blank",
            "fill_in_the_blank": "fill_blank",
            "填空题": "fill_blank",
            "填空": "fill_blank",
            "short_answer": "short_answer",
            "open_ended": "short_answer",
            "qa": "short_answer",
            "简答题": "short_answer",
            "简答": "short_answer",
            "解答题": "short_answer",
        }
        if key in alias:
            return alias[key]
    if choices:
        return "multiple_choice" if len(answers) > 1 else "single_choice"
    return None


def extract_metadata_fields(rec: dict[str, Any], default_group: str) -> dict[str, Any]:
    meta_v1 = rec.get("metadata") if isinstance(rec.get("metadata"), dict) else {}
    meta_simple = rec.get("meta_data") if isinstance(rec.get("meta_data"), dict) else {}
    exam = meta_v1.get("exam") if isinstance(meta_v1.get("exam"), dict) else {}
    src_obj = meta_v1.get("source") if isinstance(meta_v1.get("source"), dict) else {}
    ans_obj = meta_v1.get("answer") if isinstance(meta_v1.get("answer"), dict) else {}
    content = meta_v1.get("content") if isinstance(meta_v1.get("content"), dict) else {}

    group = (
        meta_simple.get("group_name")
        or meta_simple.get("group")
        or (meta_v1.get("extensions") or {}).get("group_name")
        or default_group
    )
    subject = rec.get("subject") or exam.get("subject") or meta_simple.get("subject") or "未知"
    grade = rec.get("grade") if rec.get("grade") is not None else exam.get("grade")
    source = rec.get("source") or src_obj.get("name") or meta_simple.get("paper_name") or ""
    difficulty = rec.get("difficulty") or content.get("difficulty") or meta_simple.get("difficulty")
    answer_slots = (
        meta_simple.get("answer_slots")
        or ans_obj.get("answer_slots")
        or rec.get("answer_slots")
        or []
    )
    if not isinstance(answer_slots, list):
        answer_slots = []
    return {
        "group": str(group).strip() or default_group,
        "subject": str(subject).strip() or "未知",
        "grade": grade,
        "source": str(source).strip(),
        "difficulty": str(difficulty).strip() if difficulty is not None else None,
        "answer_slots": answer_slots,
    }


def collect_image_refs(rec: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect deduplicated relative image references in deterministic order."""
    refs: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    def add_ref(raw_path: Any, role: str = "question", choice_id: str | None = None, caption: str = "") -> None:
        if not isinstance(raw_path, str):
            return
        norm = raw_path.strip().replace("\\", "/")
        if not norm or norm in seen_paths:
            return
        if re.match(r"^https?://", norm, re.I):
            return
        seen_paths.add(norm)
        refs.append({"raw_path": norm, "role": role, "choice_id": choice_id, "caption": caption})

    # 1. Explicit v1.0.0 metadata.assets (exclude explanation/answer images!)
    meta_v1 = rec.get("metadata") if isinstance(rec.get("metadata"), dict) else {}
    assets = meta_v1.get("assets") if isinstance(meta_v1.get("assets"), list) else []
    for a in assets:
        if not isinstance(a, dict):
            continue
        role = str(a.get("role") or "question").strip().lower()
        if role in {"answer", "solution", "explanation"}:
            continue
        add_ref(a.get("path"), role=role, choice_id=a.get("choice_id"), caption=str(a.get("caption") or ""))

    # 2. Top-level img_url
    add_ref(rec.get("img_url"), role="question")

    # 3. Simple template meta_data.img_urls
    meta_simple = rec.get("meta_data") if isinstance(rec.get("meta_data"), dict) else {}
    img_urls = meta_simple.get("img_urls") if isinstance(meta_simple.get("img_urls"), list) else []
    for u in img_urls:
        add_ref(u, role="question")

    # 4. Inline Markdown links inside question & choices
    q_text = rec.get("question")
    if isinstance(q_text, str):
        for cap, rel in MD_IMAGE_RE.findall(q_text):
            add_ref(rel, role="question", caption=cap)
    choices = rec.get("choices") or rec.get("options")
    if isinstance(choices, dict):
        for key in sorted(choices):
            val = choices[key]
            if isinstance(val, str):
                for cap, rel in MD_IMAGE_RE.findall(val):
                    add_ref(rel, role="choice", choice_id=str(key).upper(), caption=cap)
    return refs


def content_fingerprint(question: str, choices: dict[str, str], image_hashes: list[str]) -> str:
    norm_q = re.sub(r"\s+", "", unicodedata.normalize("NFKC", question))
    norm_opts = sorted(
        re.sub(r"\s+", "", unicodedata.normalize("NFKC", v))
        for v in choices.values()
    )
    payload = json.dumps({"q": norm_q, "o": norm_opts, "i": sorted(image_hashes)}, ensure_ascii=False)
    return sha256_bytes(payload.encode("utf-8"))


def adapt_dataset(
    input_paths: list[Path],
    out_dir: Path,
    *,
    num_shards: int = 1,
    allow_missing_images: bool = False,
) -> dict[str, Any]:
    out_dir = out_dir.resolve()
    inputs_dir = out_dir / "inputs"
    answers_dir = out_dir / "answers"
    assets_dir = out_dir / "assets"
    reports_dir = out_dir / "reports"
    quarantine_dir = out_dir / "quarantine"
    for d in (inputs_dir, answers_dir, assets_dir, reports_dir, quarantine_dir):
        d.mkdir(parents=True, exist_ok=True)

    sources = discover_source_files(input_paths)
    if not sources:
        raise ValueError("No JSON/JSONL dataset files found in the given input paths")

    blind_items: list[dict[str, Any]] = []
    answer_items: list[dict[str, Any]] = []
    invalid_records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    fp_to_ids: dict[str, list[str]] = defaultdict(list)
    copied_assets: dict[str, str] = {}
    group_seq: Counter[str] = Counter()

    stats_by_group: Counter[str] = Counter()
    stats_by_type: Counter[str] = Counter()
    stats_by_subject: Counter[str] = Counter()
    stats_by_grade: Counter[str] = Counter()
    stats_modality: Counter[str] = Counter()
    invalid_reasons: Counter[str] = Counter()

    for default_group, file_path, base_dir in sources:
        try:
            raw_records = load_records_from_file(file_path)
        except Exception as exc:
            invalid_reasons["file_parse_error"] += 1
            invalid_records.append({"file": str(file_path), "line": 0, "reason": f"file_parse_error: {exc}"})
            continue

        for line_no, rec in raw_records:
            meta = extract_metadata_fields(rec, default_group)
            group_slug = slugify_group(meta["group"])

            question = rec.get("question")
            if not isinstance(question, str) or not question.strip():
                invalid_reasons["missing_question"] += 1
                invalid_records.append({"file": str(file_path), "line": line_no, "reason": "missing_question"})
                continue

            raw_choices = rec.get("choices") if "choices" in rec else rec.get("options", {})
            if raw_choices is None:
                raw_choices = {}
            if not isinstance(raw_choices, dict):
                invalid_reasons["invalid_choices"] += 1
                invalid_records.append({"file": str(file_path), "line": line_no, "reason": "invalid_choices"})
                continue
            choices: dict[str, str] = {}
            bad_choice = False
            for k, v in raw_choices.items():
                key = str(k).strip().upper()
                if not key or not isinstance(v, str) or not v.strip():
                    bad_choice = True
                    break
                choices[key] = v.strip()
            if bad_choice:
                invalid_reasons["empty_choice_value"] += 1
                invalid_records.append({"file": str(file_path), "line": line_no, "reason": "empty_choice_value"})
                continue

            raw_answers = rec.get("answers")
            if raw_answers is None and isinstance(rec.get("answer"), str):
                raw_answers = [rec["answer"]]
            if not isinstance(raw_answers, list):
                invalid_reasons["missing_answers"] += 1
                invalid_records.append({"file": str(file_path), "line": line_no, "reason": "missing_answers"})
                continue
            answers = [str(a).strip() for a in raw_answers if isinstance(a, (str, int, float)) and str(a).strip()]
            if not answers:
                invalid_reasons["empty_answers"] += 1
                invalid_records.append({"file": str(file_path), "line": line_no, "reason": "empty_answers"})
                continue

            qtype = normalize_question_type(rec.get("question_type"), choices, answers)
            if qtype not in VALID_QUESTION_TYPES:
                invalid_reasons["invalid_question_type"] += 1
                invalid_records.append({
                    "file": str(file_path), "line": line_no,
                    "reason": f"invalid_question_type: {rec.get('question_type')!r}",
                })
                continue

            if qtype in {"single_choice", "multiple_choice"}:
                if len(choices) < 2:
                    invalid_reasons["too_few_choices"] += 1
                    invalid_records.append({"file": str(file_path), "line": line_no, "reason": "too_few_choices"})
                    continue
                norm_ans = [a.upper() for a in answers]
                if qtype == "single_choice" and len(norm_ans) != 1:
                    invalid_reasons["single_choice_answer_count"] += 1
                    invalid_records.append({"file": str(file_path), "line": line_no, "reason": "single_choice_answer_count"})
                    continue
                if any(a not in choices for a in norm_ans):
                    invalid_reasons["answer_not_in_choices"] += 1
                    invalid_records.append({"file": str(file_path), "line": line_no, "reason": "answer_not_in_choices"})
                    continue
                answers = sorted(set(norm_ans)) if qtype == "multiple_choice" else norm_ans

            # Resolve and copy images with SHA-256 deduplication
            image_refs = collect_image_refs(rec)
            resolved_assets: list[dict[str, Any]] = []
            missing_img: str | None = None
            for idx_img, ref in enumerate(image_refs, 1):
                src_img = safe_rel_path(base_dir, ref["raw_path"])
                if src_img is None or not src_img.is_file():
                    missing_img = ref["raw_path"]
                    break
                digest = sha256_file(src_img)
                ext = src_img.suffix.lower() or ".png"
                rel_dest = f"assets/{digest}{ext}"
                if digest not in copied_assets:
                    dest_path = out_dir / rel_dest
                    if not dest_path.exists():
                        shutil.copy2(src_img, dest_path)
                    copied_assets[digest] = rel_dest
                resolved_assets.append({
                    "asset_id": f"img_{idx_img}",
                    "path": copied_assets[digest],
                    "sha256": digest,
                    "role": ref["role"],
                    "choice_id": ref["choice_id"],
                    "caption": ref["caption"],
                })
            if missing_img and not allow_missing_images:
                invalid_reasons["missing_or_unsafe_image"] += 1
                invalid_records.append({
                    "file": str(file_path), "line": line_no,
                    "reason": f"missing_or_unsafe_image: {missing_img}",
                })
                continue

            group_seq[group_slug] += 1
            raw_id = rec.get("id")
            if isinstance(raw_id, str) and raw_id.strip():
                candidate_id = f"{group_slug}__{raw_id.strip()}"
            else:
                candidate_id = f"{group_slug}__{group_seq[group_slug]:05d}"
            while candidate_id in seen_ids:
                group_seq[group_slug] += 1
                candidate_id = f"{group_slug}__{group_seq[group_slug]:05d}"
            seen_ids.add(candidate_id)

            has_images = len(resolved_assets) > 0
            fp = content_fingerprint(question, choices, [a["sha256"] for a in resolved_assets])
            fp_to_ids[fp].append(candidate_id)

            blind_rec = {
                "id": candidate_id,
                "group": meta["group"],
                "question_type": qtype,
                "question": question.strip(),
                "choices": choices,
                "subject": meta["subject"],
                "grade": meta["grade"],
                "source": meta["source"],
                "difficulty": meta["difficulty"],
                "has_images": has_images,
                "image_assets": resolved_assets,
            }
            assert not FORBIDDEN_INPUT_KEYS.intersection(blind_rec), "Blind input leaked forbidden field"

            answer_rec = {
                "id": candidate_id,
                "group": meta["group"],
                "question_type": qtype,
                "answers": answers,
                "answer_slots": meta["answer_slots"],
                "subject": meta["subject"],
                "grade": meta["grade"],
                "source": meta["source"],
                "difficulty": meta["difficulty"],
                "has_images": has_images,
                "fingerprint": fp,
            }

            blind_items.append(blind_rec)
            answer_items.append(answer_rec)

            stats_by_group[meta["group"]] += 1
            stats_by_type[qtype] += 1
            stats_by_subject[meta["subject"]] += 1
            stats_by_grade[str(meta["grade"]) if meta["grade"] is not None else "未知"] += 1
            stats_modality["带图" if has_images else "纯文字"] += 1

    # Write blind inputs & offline answers
    inputs_file = inputs_dir / "class_all_inputs.jsonl"
    answers_file = answers_dir / "class_all_answers.jsonl"
    inputs_file.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in blind_items) + ("\n" if blind_items else ""),
        encoding="utf-8",
    )
    answers_file.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in answer_items) + ("\n" if answer_items else ""),
        encoding="utf-8",
    )

    # Optional deterministic round-robin sharding (balanced across groups/types)
    shard_entries: list[dict[str, Any]] = []
    if num_shards > 1 and blind_items:
        shards_dir = inputs_dir / "shards"
        shards_dir.mkdir(parents=True, exist_ok=True)
        buckets: list[list[dict[str, Any]]] = [[] for _ in range(num_shards)]
        for idx, item in enumerate(blind_items):
            buckets[idx % num_shards].append(item)
        for s_idx, bucket in enumerate(buckets, 1):
            rel = f"inputs/shards/shard_{s_idx:02d}_of_{num_shards:02d}_inputs.jsonl"
            sp = out_dir / rel
            sp.write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in bucket) + ("\n" if bucket else ""),
                encoding="utf-8",
            )
            shard_entries.append({
                "shard_index": s_idx,
                "num_shards": num_shards,
                "path": rel,
                "count": len(bucket),
                "sha256": sha256_file(sp),
            })

    # Write quarantine log
    quarantine_file = quarantine_dir / "invalid_records.jsonl"
    quarantine_file.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in invalid_records) + ("\n" if invalid_records else ""),
        encoding="utf-8",
    )

    duplicate_clusters = [ids for ids in fp_to_ids.values() if len(ids) > 1]
    manifest = {
        "schema": "edumathbench-class-eval-v1",
        "created_at": utc_now(),
        "total_valid_items": len(blind_items),
        "total_invalid_items": len(invalid_records),
        "unique_images": len(copied_assets),
        "inputs": {
            "all": {
                "path": "inputs/class_all_inputs.jsonl",
                "count": len(blind_items),
                "sha256": sha256_file(inputs_file),
            },
            "shards": shard_entries,
        },
        "answers": {
            "all": {
                "path": "answers/class_all_answers.jsonl",
                "count": len(answer_items),
                "sha256": sha256_file(answers_file),
            }
        },
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    audit = {
        "created_at": manifest["created_at"],
        "source_file_count": len(sources),
        "total_valid_items": len(blind_items),
        "total_invalid_items": len(invalid_records),
        "unique_images": len(copied_assets),
        "duplicate_cluster_count": len(duplicate_clusters),
        "duplicate_extra_items": sum(len(c) - 1 for c in duplicate_clusters),
        "duplicate_clusters_sample": duplicate_clusters[:20],
        "by_group": dict(stats_by_group.most_common()),
        "by_question_type": dict(stats_by_type.most_common()),
        "by_subject": dict(stats_by_subject.most_common()),
        "by_grade": dict(stats_by_grade.most_common()),
        "by_modality": dict(stats_modality.most_common()),
        "invalid_reasons": dict(invalid_reasons.most_common()),
    }
    (reports_dir / "dataset_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines = [
        "# 全班汇总数据集初检报告",
        "",
        f"- 生成时间：{audit['created_at']}",
        f"- 扫描源文件数：{audit['source_file_count']}",
        f"- 有效题目总数：{audit['total_valid_items']}，隔离无效记录：{audit['total_invalid_items']}",
        f"- 唯一原图数量：{audit['unique_images']}",
        f"- 疑似完全重复簇：{audit['duplicate_cluster_count']}（涉及多余副本 {audit['duplicate_extra_items']} 题）",
        "",
        "## 按题型分布",
        *[f"- {k}：{v}" for k, v in audit["by_question_type"].items()],
        "",
        "## 按模态分布",
        *[f"- {k}：{v}" for k, v in audit["by_modality"].items()],
        "",
        "## 按学科分布",
        *[f"- {k}：{v}" for k, v in audit["by_subject"].items()],
        "",
        "## 按来源组分布",
        *[f"- {k}：{v}" for k, v in audit["by_group"].items()],
    ]
    if audit["invalid_reasons"]:
        md_lines += ["", "## 隔离原因统计", *[f"- {k}：{v}" for k, v in audit["invalid_reasons"].items()]]
    (reports_dir / "dataset_audit.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description="Adapt whole-class datasets into blind inputs, offline answers, shards, and audit reports.")
    parser.add_argument("--input", dest="inputs", action="append", required=True, help="Input file or directory (repeatable).")
    parser.add_argument("--out", required=True, help="Output directory for adapted blind dataset.")
    parser.add_argument("--num-shards", type=int, default=1, help="Number of balanced input shards to generate (default: 1).")
    parser.add_argument("--allow-missing-images", action="store_true", help="Keep records even if referenced image files are absent.")
    args = parser.parse_args()

    audit = adapt_dataset(
        [Path(p) for p in args.inputs],
        Path(args.out),
        num_shards=max(1, args.num_shards),
        allow_missing_images=args.allow_missing_images,
    )
    print(json.dumps({
        "out": str(Path(args.out).resolve()),
        "valid": audit["total_valid_items"],
        "invalid": audit["total_invalid_items"],
        "unique_images": audit["unique_images"],
        "by_question_type": audit["by_question_type"],
        "by_modality": audit["by_modality"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
