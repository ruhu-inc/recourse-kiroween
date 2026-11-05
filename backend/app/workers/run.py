"""ONE-SHOT DEVELOPMENT RUNNER — not a deployment path.

`python -m app.workers.run [--max-jobs N]` claims and processes up to N queued
jobs from the database and exits. It is a local convenience for development
without a worker service; it does not loop, poll, sleep or wait for work, and it
refuses to run in production.

The deployed worker is the private Cloud Run Service in app/workers/service.py
(min-instances=0, woken per job by authenticated Cloud Tasks requests, with a
Cloud Scheduler reconcile sweep for missed wakes; decision D35). There is no
always-on polling worker.
"""
from __future__ import annotations

import argparse
import asyncio
import logging

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.llm.factory import get_provider
from app.workers.processor import run_once

log = logging.getLogger("recourse.worker")


async def main(max_jobs: int) -> int:
    if get_settings().environment == "production":
        raise SystemExit("the one-shot development runner is refused in production")
    provider = get_provider()
    processed = 0
    while processed < max_jobs:
        async with SessionLocal() as session:
            outcome = await run_once(session, provider)
        if outcome is None:
            break
        processed += 1
        log.info("processed job: %s", outcome.get("outcome"))
    log.info("one-shot runner finished: %d job(s) processed", processed)
    return processed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-jobs", type=int, default=10)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main(args.max_jobs))
