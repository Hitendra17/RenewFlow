"""Poll for open renewal cycles and start their deterministic Temporal workflows."""

import asyncio
import logging

from app.core.telemetry import configure_application_insights

configure_application_insights()

from app.temporal.starter import start_pending_renewals

logger = logging.getLogger("renewflow.scheduler")


async def main() -> None:
    while True:
        try:
            started = await start_pending_renewals()
            if started:
                logger.info("Renewal workflow scan processed %s rows", len(started))
        except Exception:
            logger.exception("Renewal scheduler scan failed")
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
