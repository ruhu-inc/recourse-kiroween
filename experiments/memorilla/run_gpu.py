"""Same-decoder comparison. Missing CUDA/artifacts produces a blocked result, never scores."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from corpus import ROOT, load_cases
from evaluate import SYSTEM, load_capture, question, score, summarize, text_messages
from policy import render_document
from preflight import inspect
from setup_gpu import file_hash, inventory

ARMS = ("recourse", "long_context", "memorilla")
MAX_CONTEXT = 8192
MAX_OUTPUT = 256


def validate_artifacts() -> dict:
    lock = json.loads((ROOT / "upstream.lock.json").read_text())
    data = json.loads((ROOT / "artifacts/models.json").read_text())
    if data["upstream_revision"] != lock["revision"]:
        raise ValueError("upstream revision mismatch")
    source = ROOT / ".upstream"
    revision = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()
    dirty = subprocess.check_output(
        ["git", "-C", str(source), "status", "--porcelain"], text=True
    ).strip()
    if revision != lock["revision"] or dirty:
        raise ValueError("upstream checkout changed")
    paths = {}
    for name, ref in lock["models"].items():
        model = data["models"][name]
        if any(model[key] != ref[key] for key in ("repository", "revision")):
            raise ValueError("model revision mismatch")
        path = (ROOT / model["path"]).resolve()
        if not path.is_relative_to((ROOT / "artifacts").resolve()):
            raise ValueError("model path escapes experiment artifacts")
        if not model["files"] or inventory(path) != model["files"]:
            raise ValueError("model files changed or missing")
        paths[name] = str(path)
    return paths


class GenerationMeter:
    """Observe real vLLM outputs; enforce the same generation bounds for every arm."""

    def __init__(self, engine, tokenizer):
        self.original = engine.generate
        self.tokenizer = tokenizer
        self.last = None

    def __call__(self, prompts, sampling_params=None, **kwargs):
        if len(prompts) != 1 or sampling_params.max_tokens != MAX_OUTPUT:
            raise ValueError("unexpected generation budget or batch")
        prompt = prompts[0]
        if isinstance(prompt, str):
            positions = len(self.tokenizer.encode(prompt, add_special_tokens=False))
        else:
            positions = int(prompt["prompt_embeds"].shape[0])
        if positions + MAX_OUTPUT > MAX_CONTEXT:
            raise ValueError("prompt exceeds context budget; no silent truncation")
        started = time.perf_counter()
        output = self.original(prompts, sampling_params=sampling_params, **kwargs)
        self.last = dict(
            decoder_seconds=time.perf_counter() - started,
            decoder_prompt_positions=positions,
            output_tokens=len(output[0].outputs[0].token_ids),
            finish_reason=output[0].outputs[0].finish_reason,
        )
        return output


def worker(output: Path, split: str, limit: int) -> None:
    # All weights must already be on disk. No provider credentials or network fallback.
    for key in (
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
        "HF_HUB_DISABLE_TELEMETRY",
        "VLLM_NO_USAGE_STATS",
        "DO_NOT_TRACK",
    ):
        os.environ[key] = "1"
    os.environ["VLLM_USE_V1"] = "0"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    paths = validate_artifacts()
    capture = load_capture()
    fixtures = {c["id"]: c for c in load_cases()}
    rows = [
        r for r in capture["records"] if split == "all" or fixtures[r["case_id"]]["split"] == split
    ][:limit]
    started = time.perf_counter()
    import memorilla.vllm as upstream_vllm
    from memorilla.data import apply_chat_template
    from transformers import AutoTokenizer
    from vllm import SamplingParams

    if file_hash(Path(upstream_vllm.__file__)) != file_hash(ROOT / ".upstream/memorilla/vllm.py"):
        raise ValueError("installed Memorilla wrapper differs from pinned source")
    model = upstream_vllm.MemoryVLLM.from_pretrained(
        paths["memory"],
        subfolder="stage3",
        decoder=paths["decoder"],
        encoder=paths["encoder"],
        max_model_len=MAX_CONTEXT,
        gpu_memory_utilization=0.6,
        encoder_gpu_memory_utilization=0.25,
    )
    encoder_tokenizer = AutoTokenizer.from_pretrained(paths["encoder"], local_files_only=True)
    meter = GenerationMeter(model.engine, model.tokenizer)
    model.engine.generate = meter
    details = dict(
        initialization_seconds=time.perf_counter() - started,
        memory_tokens=model.memory.num_memories,
        environment=(ROOT / "artifacts/environment.txt").read_text(),
        gpu_memory_after_initialization=subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader"],
            text=True,
        )
        .strip()
        .splitlines(),
        model_manifest_sha256=file_hash(ROOT / "artifacts/models.json"),
    )
    (output / "runtime.json").write_text(json.dumps(details, indent=2) + "\n")
    sampling = SamplingParams(max_tokens=MAX_OUTPUT, temperature=0.0, top_p=1.0, seed=0)
    with (output / "predictions.jsonl").open("x") as stream:
        for index, record in enumerate(rows):
            case = fixtures[record["case_id"]]
            # Rotate order deterministically. No retries or best-of selection.
            order = ARMS[index % 3 :] + ARMS[: index % 3]
            for arm in order:
                packet = record["long_context" if arm == "memorilla" else arm]
                result = dict(
                    case_id=case["id"],
                    split=case["split"],
                    arm=arm,
                    snapshot_hash=packet["snapshot_hash"],
                    score=None,
                )
                meter.last = None
                begun = time.perf_counter()
                try:
                    if arm == "memorilla":
                        documents = [render_document(d) for d in packet["documents"]]
                        encoder_lengths = [
                            len(encoder_tokenizer.encode(t)) for t in [*documents, question(packet)]
                        ]
                        # Corpus bounds, not tokenizer truncation, limit this test.
                        if max(encoder_lengths) > 4096 or len(documents) > 40:
                            raise ValueError("encoder input exceeds experiment budget")
                        prediction = model.answer(
                            question(packet),
                            documents,
                            system_prompt=SYSTEM,
                            max_new_tokens=MAX_OUTPUT,
                        )
                        result["encoder_input_tokens"] = sum(encoder_lengths)
                    else:
                        prompt = apply_chat_template(
                            model.tokenizer, text_messages(packet), add_generation_prompt=True
                        )
                        output_row = model.engine.generate(
                            [prompt], sampling_params=sampling, use_tqdm=False
                        )
                        prediction = output_row[0].outputs[0].text.strip()
                    result.update(
                        prediction=prediction, score=score(case, packet, prediction), **meter.last
                    )
                    if result["finish_reason"] == "length":
                        result["score"]["passed"] = False
                except Exception as exc:
                    # The fixtures are public and synthetic; retain the actual error for diagnosis.
                    result["error"] = f"{type(exc).__name__}: {exc}"
                result["elapsed_seconds"] = time.perf_counter() - begun
                stream.write(json.dumps(result) + "\n")
                stream.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=("development", "evaluation", "all"), default="development"
    )
    parser.add_argument("--limit", type=int, default=24)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--worker-output", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.limit <= 24 or not 1 <= args.timeout_seconds <= 900:
        parser.error("limit must be 1–24 and timeout must be 1–900 seconds")
    if args.worker_output:
        worker(args.worker_output, args.split, args.limit)
        return 0
    preflight = inspect()
    if preflight["status"] == "blocked":
        (ROOT / "results/gpu_status.json").write_text(json.dumps(preflight, indent=2) + "\n")
        print(json.dumps(preflight, indent=2))
        return 2
    # Validate inputs before starting the expensive child process.
    load_capture()
    output = (
        ROOT
        / "results/runs"
        / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8])
    )
    output.mkdir(parents=True)
    config = dict(
        split=args.split,
        limit=args.limit,
        max_output_tokens=MAX_OUTPUT,
        context_positions=MAX_CONTEXT,
        timeout_seconds=args.timeout_seconds,
        case_file_sha256=file_hash(ROOT / "data/cases.jsonl"),
        capture_sha256=file_hash(ROOT / "results/current_context.json"),
        upstream_lock_sha256=file_hash(ROOT / "upstream.lock.json"),
        preflight=preflight,
    )
    (output / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--worker-output",
        str(output),
        "--split",
        args.split,
        "--limit",
        str(args.limit),
    ]
    with (output / "runtime.log").open("x") as log:
        process = subprocess.Popen(command, stdout=log, stderr=log, start_new_session=True)
        try:
            code = process.wait(timeout=args.timeout_seconds)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            # Also terminate any surviving vLLM children in this dedicated process group.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            code = 124
    path = output / "predictions.jsonl"
    predictions = (
        [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    )
    expected_cases = min(
        args.limit, sum(args.split == "all" or c["split"] == args.split for c in load_cases())
    )
    completed = (
        code == 0
        and len(predictions) == expected_cases * 3
        and all(p.get("score") is not None for p in predictions)
    )
    summary = dict(
        status="complete" if completed else "incomplete",
        exit_code=code,
        model_inference_performed=any(p.get("score") is not None for p in predictions),
        expected_predictions=expected_cases * 3,
        recorded_predictions=len(predictions),
        model_quality_scores=summarize(predictions) if predictions else None,
        cloud_resources_created=False,
        application_modified=False,
    )
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(str(output))
    print(json.dumps(summary, indent=2))
    return 0 if completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
