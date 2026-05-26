"""CLI run subcommands.

Handles run inspect and list commands.
"""

from __future__ import annotations

from pathlib import Path

import click

from app.cli import get_runtime_base
from app.runtime.approval_store import ApprovalStore
from app.runtime.event_store import EventStore
from app.runtime.state_store import StateStore
from app.service.runtime_service import RuntimeService


def _get_runtime_service() -> RuntimeService:
    """Create a RuntimeService with the default stores."""
    base = get_runtime_base()
    state_store = StateStore(base)
    event_store = EventStore(base / "events")
    approval_store = ApprovalStore(base)

    # Create a minimal ApprovalService for resolve_approval (won't have callbacks)
    from app.runtime.approval_service import ApprovalService
    from app.runtime.run_lifecycle import RunLifecycle

    lifecycle = RunLifecycle(state_store)
    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
    )

    return RuntimeService(state_store, event_store, approval_store, approval_service)


@click.group(name="run")
def run():
    """Manage article runs."""
    pass


@run.command("inspect")
@click.argument("run_id")
def run_inspect(run_id: str):
    """Show details of a specific run.

    RUN_ID: The run id to inspect
    """
    service = _get_runtime_service()
    run = service.get_run(run_id)

    if run is None:
        click.echo(f"Run not found: {run_id}", err=True)
        raise SystemExit(1)

    click.echo(f"Run: {run.run_id}")
    click.echo(f"  Session ID: {run.session_id}")
    click.echo(f"  Agent: {run.agent_name}")
    click.echo(f"  Status: {run.status.value}")
    click.echo(f"  Input Ref: {run.input_ref}")
    click.echo(f"  Output Ref: {run.output_ref or 'none'}")
    click.echo(f"  Last Error: {run.last_error or 'none'}")
    click.echo(f"  Created: {run.created_at.isoformat()}")
    click.echo(f"  Updated: {run.updated_at.isoformat()}")

    if run.current_step:
        click.echo("  Current Step:")
        for key, value in run.current_step.items():
            click.echo(f"    {key}: {value}")

    # Show events for this run.
    events = service.get_events(run_id)
    if events:
        click.echo(f"  Events ({len(events)}):")
        for event in events[-10:]:  # Show last 10 events
            click.echo(f"    - {event.timestamp.isoformat()} | {event.event_type}")
            if event.payload:
                for key, value in event.payload.items():
                    click.echo(f"        {key}: {value}")


@run.command("list")
def run_list():
    """List all runs."""
    service = _get_runtime_service()
    runs = service.list_runs()

    if not runs:
        click.echo("No runs found.")
        return

    click.echo(f"{'RUN ID':<40} {'AGENT':<20} {'STATUS':<15} {'CREATED'}")
    click.echo("-" * 100)
    for r in runs:
        click.echo(f"{r.run_id:<40} {r.agent_name:<20} {r.status.value:<15} {r.created_at.isoformat()}")
