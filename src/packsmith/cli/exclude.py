# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

import asyncio
from pathlib import Path

import typer

from packsmith.cli.add import resolve_hit, save_manifest, search
from packsmith.cli.ui import console
from packsmith.core.models import (
    ERROR_NOT_IN_PACK,
    ExcludedProject,
    Manifest,
    ProjectType,
)


def exclude(name: str, project_type: ProjectType) -> None:
    """Exclude a Modrinth project from the current pack and its dependencies."""
    path = Path.cwd()
    register_file = path / "meta.json"
    lock_file = path / "lock.toml"

    if not register_file.exists() or not lock_file.exists():
        raise RuntimeError(ERROR_NOT_IN_PACK)

    manifest = Manifest.model_validate_json(register_file.read_text("utf-8"))
    result = asyncio.run(
        # Exclusion must find projects even when they have no version for this
        # pack's game version or loader.
        search(name, project_type)
    )
    hit = resolve_hit(result.match(name, project_type), console)
    if hit is None:
        raise typer.Exit(code=1)

    if any(project.project_id == hit.project_id for project in manifest.excluded):
        console.print(f"[yellow]{hit.title} is already excluded.[/yellow]")
        return

    manifest.excluded.append(
        ExcludedProject(
            name=hit.title,
            project_id=hit.project_id,
            project_type=hit.project_type,
        )
    )
    for root_list in (manifest.mods, manifest.resourcepacks, manifest.shaderpacks):
        root_list[:] = [
            root for root in root_list if root.project_id != hit.project_id
        ]

    save_manifest(register_file, manifest)
    console.print(
        f"[green]Excluded[/green] {hit.title} ({hit.project_type}). "
        "Run 'packsmith resolve' to remove it and its dependency entry from the lock."
    )
