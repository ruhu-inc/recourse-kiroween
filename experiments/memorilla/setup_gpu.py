"""Prepare only this experiment's environment on an existing Linux CUDA machine."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
from pathlib import Path

from corpus import ROOT
from preflight import has_protocol_gpu


def run(*args: str) -> str:
    return subprocess.check_output(args, text=True, cwd=ROOT).strip()


def file_hash(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def inventory(path: Path) -> dict:
    return {
        str(p.relative_to(path)): file_hash(p)
        for p in sorted(path.rglob("*"))
        if p.is_file() and ".cache" not in p.relative_to(path).parts
    }


def download() -> None:
    # Executed with the isolated environment's Python, never the application environment.
    from huggingface_hub import snapshot_download

    lock = json.loads((ROOT / "upstream.lock.json").read_text())
    models = {}
    for name, ref in lock["models"].items():
        target = ROOT / "artifacts" / name
        kwargs = (
            {"allow_patterns": [f"{lock['checkpoint_subfolder']}/*", "README.md", "LICENSE*"]}
            if name == "memory"
            else {}
        )
        snapshot_download(
            repo_id=ref["repository"], revision=ref["revision"], local_dir=str(target), **kwargs
        )
        models[name] = {**ref, "path": str(target.relative_to(ROOT)), "files": inventory(target)}
    (ROOT / "artifacts/models.json").write_text(
        json.dumps(
            {
                "upstream_revision": lock["revision"],
                "models": models,
            },
            indent=2,
        )
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download-models", action="store_true", help="internal isolated-env step")
    args = parser.parse_args()
    if platform.system() != "Linux" or shutil.which("nvidia-smi") is None:
        raise SystemExit(
            "Setup requires an existing Linux CUDA machine; nothing installed or downloaded."
        )
    gpu = run("nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader")
    if not has_protocol_gpu(gpu.splitlines()):
        raise SystemExit(
            "The current unquantized protocol targets one 80 GB GPU; nothing downloaded."
        )
    if args.download_models:
        download()
        return
    if not shutil.which("uv"):
        raise SystemExit(
            "Install uv on the GPU host first; this script does not change global packages."
        )
    lock = json.loads((ROOT / "upstream.lock.json").read_text())
    upstream = ROOT / ".upstream"
    if not upstream.exists():
        run("git", "clone", "--no-checkout", lock["repository"], str(upstream))
        run("git", "-C", str(upstream), "checkout", "--detach", lock["revision"])
    if run("git", "-C", str(upstream), "rev-parse", "HEAD") != lock["revision"]:
        raise SystemExit("Existing upstream checkout has a different revision; left unchanged.")
    if run("git", "-C", str(upstream), "status", "--porcelain"):
        raise SystemExit("Existing upstream checkout is dirty; left unchanged.")
    env = ROOT / ".venv"
    if not env.exists():
        run("uv", "venv", "--python", "3.11", str(env))
    python = str(env / "bin/python")
    override = ROOT / "gpu-overrides.txt"
    run("uv", "pip", "install", "--python", python, "--overrides", str(override), str(upstream))
    (ROOT / "artifacts").mkdir(exist_ok=True)
    (ROOT / "artifacts/environment.txt").write_text(
        run("uv", "pip", "freeze", "--python", python) + "\n"
    )
    subprocess.run([python, str(Path(__file__).resolve()), "--download-models"], check=True)
    print("Isolated environment and pinned model snapshots prepared. No application files changed.")


if __name__ == "__main__":
    main()
