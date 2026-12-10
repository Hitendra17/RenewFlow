import asyncio

from app.core.telemetry import configure_application_insights

configure_application_insights()

from temporalio.worker import Worker

from app.activities.renewal import (
    confirm_renewal_after_payment,
    create_agent_task,
    escalate_payment,
    initiate_payment,
    prepare_renewal,
    reconcile_payment,
    record_customer_decision,
    record_renewal_event,
    resolve_agent_task,
    send_renewal_notice,
)
from app.core.config import settings
from app.temporal.client import temporal_client
from app.workflows.renewal import PolicyRenewalWorkflow


async def main() -> None:
    client = await temporal_client()
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[PolicyRenewalWorkflow],
        activities=[
            prepare_renewal,
            record_renewal_event,
            send_renewal_notice,
            record_customer_decision,
            create_agent_task,
            resolve_agent_task,
            escalate_payment,
            initiate_payment,
            reconcile_payment,
            confirm_renewal_after_payment,
        ],
    )
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
