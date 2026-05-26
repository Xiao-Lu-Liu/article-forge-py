"""CLI workflow subcommands.

Handles workflow create, list, status, next, and delete commands.
"""

from __future__ import annotations

from pathlib import Path

import click

from app.cli import get_runtime_base
from app.runtime.bootstrap import RuntimeBootstrap
from app.storage.workflow_store import WorkflowStore
from app.service.workflow_service import WorkflowService


def _get_workflow_service() -> WorkflowService:
    """Create a WorkflowService with the default store."""
    base = get_runtime_base()
    store = WorkflowStore(base)
    return WorkflowService(store)


def _get_runtime_bootstrap() -> RuntimeBootstrap:
    """Create a RuntimeBootstrap with the default runtime."""
    base = get_runtime_base()
    return RuntimeBootstrap(base)


@click.group(name="workflow")
def workflow():
    """Manage article workflows."""
    pass


@workflow.command("create")
@click.argument("slug")
def workflow_create(slug: str):
    """Create a new article workflow.

    SLUG: Unique identifier for the article (e.g., my-article)
    """
    service = _get_workflow_service()

    try:
        workflow_run = service.create_workflow(slug)
        click.echo(f"Created workflow: {workflow_run.slug}")
        click.echo(f"  ID: {workflow_run.workflow_run_id}")
        click.echo(f"  Stage: {workflow_run.stage.value}")
        click.echo(f"  Status: {workflow_run.status.value}")
    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)


@workflow.command("list")
def workflow_list():
    """List all workflows."""
    service = _get_workflow_service()
    workflows = service.list_workflows()

    if not workflows:
        click.echo("No workflows found.")
        return

    click.echo(f"{'SLUG':<30} {'STAGE':<20} {'STATUS':<15} {'ID'}")
    click.echo("-" * 90)
    for wf in workflows:
        click.echo(f"{wf.slug:<30} {wf.stage.value:<20} {wf.status.value:<15} {wf.workflow_run_id}")


@workflow.command("status")
@click.argument("slug")
def workflow_status(slug: str):
    """Show the status of a workflow.

    SLUG: The workflow slug
    """
    service = _get_workflow_service()
    workflow_run = service.get_workflow(slug)

    if workflow_run is None:
        click.echo(f"Workflow not found: {slug}", err=True)
        raise SystemExit(1)

    click.echo(f"Workflow: {workflow_run.slug}")
    click.echo(f"  ID: {workflow_run.workflow_run_id}")
    click.echo(f"  Stage: {workflow_run.stage.value}")
    click.echo(f"  Round: {workflow_run.round}")
    click.echo(f"  Status: {workflow_run.status.value}")
    click.echo(f"  Current Agent: {workflow_run.current_agent or 'none'}")
    click.echo(f"  Latest Run ID: {workflow_run.latest_run_id or 'none'}")
    click.echo(f"  Created: {workflow_run.created_at.isoformat()}")
    click.echo(f"  Updated: {workflow_run.updated_at.isoformat()}")

    if workflow_run.artifact_index:
        click.echo("  Artifacts:")
        for artifact in workflow_run.artifact_index:
            round_str = f" (round {artifact.round})" if artifact.round else ""
            click.echo(f"    - {artifact.artifact_type}: {artifact.file_name}{round_str}")

    if workflow_run.run_history:
        click.echo("  Run History:")
        for entry in workflow_run.run_history:
            click.echo(f"    - {entry.agent} at {entry.stage.value} (round {entry.round})")


@workflow.command("next")
@click.argument("slug")
def workflow_next(slug: str):
    """Advance a workflow to the next step.

    SLUG: The workflow slug
    """
    service = _get_workflow_service()
    bootstrap = _get_runtime_bootstrap()

    try:
        workflow_run = service.step_workflow(slug, bootstrap.orchestrator.step)
        click.echo(f"Workflow: {workflow_run.slug}")
        click.echo(f"  Stage: {workflow_run.stage.value}")
        click.echo(f"  Status: {workflow_run.status.value}")
        click.echo(f"  Round: {workflow_run.round}")

        if workflow_run.status.value in ("blocked", "completed", "failed"):
            click.echo(f"\nWorkflow is in terminal state: {workflow_run.status.value}")

    except ValueError as e:
        click.echo(f"Error: {e}", err=True)
        raise SystemExit(1)


@workflow.command("delete")
@click.argument("slug")
@click.confirmation_option(prompt="Are you sure you want to delete this workflow?")
def workflow_delete(slug: str):
    """Delete a workflow.

    SLUG: The workflow slug
    """
    service = _get_workflow_service()
    deleted = service.delete_workflow(slug)

    if deleted:
        click.echo(f"Deleted workflow: {slug}")
    else:
        click.echo(f"Workflow not found: {slug}", err=True)
        raise SystemExit(1)
