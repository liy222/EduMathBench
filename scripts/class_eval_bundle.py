"""Run the existing offline scorer and package the class evaluation deliverables."""
from pathlib import Path
import subprocess
import sys
import zipfile

BASE_FILES = ("predictions.jsonl", "run_summary.json", "run_config.json")
SCORE_FILES = ("score.json", "by_dimension.csv", "item_outcomes.jsonl", "spot_check_sample.csv")
RETRYABLE = {"timeout", "transport_error", "api_error", "invalid_response"}


def score_and_bundle(out_dir: Path, answers: Path | None) -> Path:
    files = BASE_FILES
    bundle = out_dir / f"{out_dir.name}_pr_bundle.zip"
    bundle.unlink(missing_ok=True)
    if answers is not None:
        subprocess.run([
            sys.executable, "scripts/class_scorer.py",
            "--predictions", str(out_dir / "predictions.jsonl"),
            "--answers", str(answers), "--out-dir", str(out_dir), "--spot-check", "40",
        ], check=True)
        files += SCORE_FILES
    temporary = bundle.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in files:
                archive.write(out_dir / name, arcname=name)
        temporary.replace(bundle)
    finally:
        temporary.unlink(missing_ok=True)
    return bundle
