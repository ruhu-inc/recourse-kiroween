#!/usr/bin/env bash
# Run only the synthetic experiment in its dedicated directory on a disposable GPU VM.
set -Eeuo pipefail
cd "${1:?Pass the absolute experiment directory}"
mkdir -p artifacts
exec 9>artifacts/job.lock
if ! flock -n 9; then exit 0; fi
trap 'code=$?; printf "%s\n" "$code" > artifacts/job_exit_code; date -u +%FT%TZ > artifacts/job_finished_at; exit "$code"' EXIT
date -u +%FT%TZ > artifacts/job_started_at
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
export UV_INSTALL_DIR="$PWD/artifacts/tools"
export UV_NO_MODIFY_PATH=1
export UV_CACHE_DIR="$PWD/artifacts/uv-cache"
export PATH="$UV_INSTALL_DIR:$PATH"
if ! command -v uv >/dev/null; then
    curl --fail --location --proto '=https' --tlsv1.2 \
        https://astral.sh/uv/install.sh -o artifacts/install-uv.sh
    sh artifacts/install-uv.sh
fi
uv --version
timeout 2400 python3 setup_gpu.py
.venv/bin/python preflight.py --output results/gpu_preflight.json
.venv/bin/python run_gpu.py --split development
.venv/bin/python run_gpu.py --split evaluation
cp artifacts/environment.txt results/gpu_environment.txt
cp artifacts/models.json results/gpu_artifact_inventory.json
