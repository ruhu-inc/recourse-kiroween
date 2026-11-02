"""Worker entry point: `python -m app.workers.run`.

Polls the processing_jobs table. Deploy as a dedicated Cloud Run worker service
(min-instances >= 1) or locally alongside the API. Multiple workers are safe:
claims use SKIP LOCKED and fenced completion.
"""
from __future__ import annotations

import asyncio
import logging

from app.db.session import SessionLocal
from app.llm.factory import get_provider
from app.workers.processor import run_once

log = logging.getLogger("recourse.worker")
IDLE_SLEEP_SECONDS = 1.0


async def main() -> None:
    provider = get_provider()
    log.info("worker started")
    while True:
        async with SessionLocal() as session:
            try:
                outcome = await run_once(session, provider)
            except Exception:  # keep the loop alive; the lease will expire
                log.exception("job processing failed")
                outcome = None
        if outcome is None:
            await asyncio.sleep(IDLE_SLEEP_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
