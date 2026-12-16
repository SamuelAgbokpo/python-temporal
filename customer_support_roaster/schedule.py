from datetime import timedelta
from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleSpec,
    ScheduleIntervalSpec, ScheduleState, SchedulePolicy, ScheduleOverlapPolicy, ScheduleUpdate)
from temporalio.service import RPCError, RPCStatusCode
from customer_support_roaster.config import TASK_QUEUE, ENABLE_ROSTER_SCHEDULE, writes_enabled, ROSTER_SYNC_INTERVAL_MINUTES, ROSTER_SCHEDULE_ID, ROSTER_WORKFLOW_ID
from customer_support_roaster.workflows.roster_workflow import SupportRosterWorkflow

SCHEDULE_ID = ROSTER_SCHEDULE_ID

async def ensure_roster_schedule(client):
    handle = client.get_schedule_handle(SCHEDULE_ID)
    enabled = ENABLE_ROSTER_SCHEDULE
    dry_run = not writes_enabled()
    try:
        await handle.describe()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        if not enabled:
            return
        interval = ROSTER_SYNC_INTERVAL_MINUTES
        if interval < 1:
            raise ValueError("Roster interval must be positive")
        await client.create_schedule(SCHEDULE_ID, Schedule(
            action=ScheduleActionStartWorkflow(SupportRosterWorkflow.run, dry_run,
                id=ROSTER_WORKFLOW_ID, task_queue=TASK_QUEUE),
            spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=interval))]),
            policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
            state=ScheduleState(paused=True)))
        return
    if not enabled:
        await handle.pause(note="Roster schedule disabled by configuration")
        return
    interval = ROSTER_SYNC_INTERVAL_MINUTES
    if interval < 1:
        raise ValueError("Roster interval must be positive")
    def update(input):
        schedule = input.description.schedule
        schedule.action = ScheduleActionStartWorkflow(SupportRosterWorkflow.run, dry_run,
            id=ROSTER_WORKFLOW_ID, task_queue=TASK_QUEUE)
        schedule.spec = ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=interval))])
        schedule.policy.overlap = ScheduleOverlapPolicy.SKIP
        return ScheduleUpdate(schedule=schedule)
    await handle.update(update)
