"""CLI approval subcommands.

Handles approval list, approve, and deny commands.
"""

from __future__ import annotations

from pathlib import Path

import click

from app.cli import get_runtime_base
from app.runtime.approval_store import ApprovalStore
from app.runtime.approval_service import ApprovalService
from app.runtime.event_store import EventStore
from app.runtime.models import ApprovalStatus
from app.runtime.run_lifecycle import RunLifecycle
from app.runtime.state_store import StateStore
from app.service.runtime_service import RuntimeService


def _get_runtime_service() -> RuntimeService:
    """Create a RuntimeService with the default stores."""
    base = get_runtime_base()
    state_store = StateStore(base)
    event_store = EventStore(base / "events")
    approval_store = ApprovalStore(base)

    lifecycle = RunLifecycle(state_store)
    approval_service = ApprovalService(
        approval_store=approval_store,
        lifecycle=lifecycle,
        event_store=event_store,
        state_store=state_store,
    )

    return RuntimeService(state_store, event_store, approval_store, approval_service)


@click.group(name="approval")
def approval():
    """Manage approval requests."""
    pass


@approval.command("list")
def approval_list():
    """List all pending approval requests."""
    service = _get_runtime_service()
    pending = service.list_pending_approvals()

    if not pending:
        click.echo("No pending approvals.")
        return

    click.echo(f"{'APPROVAL ID':<40} {'TITLE':<30} {'SCOPE':<15} {'RUN ID'}")
    click.echo("-" * 110)
    for a in pending:
        click.echo(f"{a.approval_id:<40} {a.title:<30} {a.scope.value:<15} {a.run_id}")
        click.echo(f"  Reason: {a.reason}")
        if a.payload:
            click.echo(f"  Payload: {a.payload}")
        click.echo(f"  Created: {a.created_at.isoformat()}")
        click.echo()


@approval.command("approve")
@click.argument("approval_id")
@click.option("--always", is_flag=True, help="Grant permanent approval for this scope")
@click.option("--feedback", default=None, help="Optional feedback message")
def approval_approve(approval_id: str, always: bool, feedback: str | None):
    """Approve a pending approval request.

    APPROVAL_ID: The approval id to approve

    Use --always to grant permanent approval for this scope.
    """
    service = _get_runtime_service()

    # Check if approval exists and is pending.
    approval_req = service.get_approval(approval_id)
    if approval_req is None:
        click.echo(f"Approval not found: {approval_id}", err=True)
        raise SystemExit(1)

    if approval_req.status != ApprovalStatus.PENDING:
        click.echo(f"Approval already resolved: {approval_id} (status: {approval_req.status.value})", err=True)
        raise SystemExit(1)

    status = ApprovalStatus.APPROVED_ALWAYS if always else ApprovalStatus.APPROVED_ONCE

    try:
        updated = service.resolve_approval(approval_id, status, feedback)
        click.echo(f"Approved: {approval_id}")
        click.echo(f"  Status: {updated.status.value}")
        if updated.resolved_at:
            click.echo(f"  Resolved at: {updated.resolved_at.isoformat()}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)


@approval.command("deny")
@click.argument("approval_id")
@click.option("--feedback", default=None, help="Optional feedback message")
def approval_deny(approval_id: str, feedback: str | None):
    """Deny a pending approval request.

    APPROVAL_ID: The approval id to deny
    """
    service = _get_runtime_service()

    # Check if approval exists and is pending.
    approval_req = service.get_approval(approval_id)
    if approval_req is None:
        click.echo(f"Approval not found: {approval_id}", err=True)
        raise SystemExit(1)

    if approval_req.status != ApprovalStatus.PENDING:
        click.echo(f"Approval already resolved: {approval_id} (status: {approval_req.status.value})", err=True)
        raise SystemExit(1)

    try:
        updated = service.resolve_approval(approval_id, ApprovalStatus.DENIED, feedback)
        click.echo(f"Denied: {approval_id}")
        click.echo(f"  Status: {updated.status.value}")
        if updated.resolved_at:
            click.echo(f"  Resolved at: {updated.resolved_at.isoformat()}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)
