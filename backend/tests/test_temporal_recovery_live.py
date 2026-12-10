"""Live Temporal server recovery check; enable with RUN_TEMPORAL_LIVE_TESTS=1."""

import asyncio
import os
from uuid import uuid4

import pytest
from temporalio import workflow
from temporalio.client import Client
from temporalio.worker import Worker


@workflow.defn
class RecoveryProbeWorkflow:
    def __init__(self):
        self._resume = False
        self._state = "STARTING"

    @workflow.signal
    async def resume(self):
        self._resume = True

    @workflow.query
    def current_state(self) -> str:
        return self._state

    @workflow.run
    async def run(self) -> str:
        self._state = "WAITING_FOR_SIGNAL"
        await workflow.wait_condition(lambda: self._resume)
        self._state = "COMPLETED_AFTER_RESTART"
        return self._state


@pytest.mark.asyncio
async def test_workflow_recovers_after_worker_restart():
    if os.getenv("RUN_TEMPORAL_LIVE_TESTS") != "1":
        pytest.skip("Set RUN_TEMPORAL_LIVE_TESTS=1 to use a live Temporal dev server")
    client = await Client.connect(os.getenv("TEMPORAL_ADDRESS", "localhost:7233"))
    queue = f"renewflow-recovery-{uuid4()}"
    handle = None

    async with Worker(client, task_queue=queue, workflows=[RecoveryProbeWorkflow]):
        handle = await client.start_workflow(
            RecoveryProbeWorkflow.run,
            id=f"recovery-probe-{uuid4()}",
            task_queue=queue,
        )
        for _ in range(100):
            if await handle.query(RecoveryProbeWorkflow.current_state) == "WAITING_FOR_SIGNAL":
                break
            await asyncio.sleep(0.05)
        assert await handle.query(RecoveryProbeWorkflow.current_state) == "WAITING_FOR_SIGNAL"

    assert handle is not None
    async with Worker(client, task_queue=queue, workflows=[RecoveryProbeWorkflow]):
        await handle.signal(RecoveryProbeWorkflow.resume)
        result = await asyncio.wait_for(handle.result(), timeout=10)
    assert result == "COMPLETED_AFTER_RESTART"
