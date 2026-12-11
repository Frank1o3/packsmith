# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

import asyncio
from pathlib import Path

import typer

from packsmith.cli.add import resolve_hit, save_manifest, search
from packsmith.cli.ui import console
from packsmith.core.models import (
    ERROR_NOT_IN_PACK,
    ConflictProject,
    Manifest,
    PackProjectType,
    ProjectConflict,
)


def conflict(
    preferred_name: str,
    preferred_type: PackProjectType,
    conflicting_name: str,
    conflicting_type: PackProjectType,
) -> None:
    """Prefer one project whenever another conflicting project is selected."""
    manifest_path = Path.cwd() / "meta.json"
    lock_path = Path.cwd() / "lock.toml"
    if not manifest_path.exists() or not lock_path.exists():
        raise RuntimeError(ERROR_NOT_IN_PACK)

    manifest = Manifest.model_validate_json(manifest_path.read_text("utf-8"))

    preferred_result = asyncio.run(search(preferred_name, preferred_type))
    preferred_hit = resolve_hit(
        preferred_result.match(preferred_name, preferred_type), console
    )
    if preferred_hit is None:
        raise typer.Exit(code=1)

    conflicting_result = asyncio.run(search(conflicting_name, conflicting_type))
    conflicting_hit = resolve_hit(
        conflicting_result.match(conflicting_name, conflicting_type), console
    )
    if conflicting_hit is None:
        raise typer.Exit(code=1)

    if preferred_hit.project_id == conflicting_hit.project_id:
        raise typer.BadParameter("A project cannot conflict with itself.")

    preferred = ConflictProject(
        project_id=preferred_hit.project_id,
        name=preferred_hit.title,
        project_type=preferred_type,
    )
    conflicting = ConflictProject(
        project_id=conflicting_hit.project_id,
        name=conflicting_hit.title,
        project_type=conflicting_type,
    )

    overrides = {
        rule.conflicting.project_id: rule.preferred.project_id
        for rule in manifest.conflicts
        if rule.conflicting.project_id != conflicting.project_id
    }
    overrides[conflicting.project_id] = preferred.project_id
    current = preferred.project_id
    visited = {conflicting.project_id}
    while current in overrides:
        if current in visited:
            raise typer.BadParameter("This conflict rule would create an override cycle.")
        visited.add(current)
        current = overrides[current]

    manifest.conflicts = [
        rule
        for rule in manifest.conflicts
        if rule.conflicting.project_id != conflicting.project_id
    ]
    manifest.conflicts.append(
        ProjectConflict(preferred=preferred, conflicting=conflicting)
    )
    save_manifest(manifest_path, manifest)

    console.print(
        f"[green]Conflict rule saved:[/green] prefer {preferred.name} "
        f"({preferred.project_type}) over {conflicting.name} "
        f"({conflicting.project_type}). Run 'packsmith resolve' to apply it."
    )
