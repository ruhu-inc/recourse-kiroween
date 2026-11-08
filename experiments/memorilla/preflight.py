"""No downloads or provider calls: distinguish a prepared test from a GPU result."""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import platform
import shutil
import subprocess
from pathlib import Path

from corpus import ROOT


def has_protocol_gpu(rows: list[str]) -> bool:
    """This unquantized protocol targets one 80 GB GPU, not pooled small cards."""
    for row in csv.reader(rows):
        try:
            if float(row[1].strip().split()[0]) >= 76000:
                return True
        except (ValueError, IndexError):
            continue
    return False


def inspect() -> dict:
    reasons = []
    if platform.system() != "Linux":
        reasons.append("published Memorilla/vLLM route requires Linux CUDA")
    cuda = shutil.which("nvidia-smi")
    if not cuda:
        reasons.append("nvidia-smi unavailable; no CUDA GPU verified")
    gpu = None
    if cuda:
        proc = subprocess.run(
            [cuda, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            text=True,
            capture_output=True,
            timeout=15,
        )
        if proc.returncode:
            reasons.append("GPU inspection failed")
        else:
            gpu = proc.stdout.strip().splitlines()
            if not has_protocol_gpu(gpu):
                reasons.append("no single 80 GB GPU found for the current unquantized protocol")
    if importlib.util.find_spec("memorilla") is None:
        reasons.append("isolated Memorilla dependency environment not installed")
    if not (ROOT / "artifacts/models.json").exists():
        reasons.append("pinned model artifacts have not been downloaded")
    return dict(
        status="blocked" if reasons else "ready_for_gpu_run",
        host=platform.system(),
        architecture=platform.machine(),
        gpu=gpu,
        hardware_ready=platform.system() == "Linux" and has_protocol_gpu(gpu or []),
        reasons=reasons,
        model_inference_performed=False,
        model_quality_scores=None,
        cloud_resources_created=False,
        application_modified=False,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results/local_preflight.json")
    args = parser.parse_args()
    result = inspect()
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
