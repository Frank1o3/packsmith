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
    ProjectInclusion,
)


def include(
    included_name: str,
    included_type: PackProjectType,
    connector: str,
    with_name: str,
    with_type: PackProjectType,
) -> None:
    """Include one project whenever another project is selected."""
    if connector.casefold() != "with":
        raise typer.BadParameter("Use the literal 'with' between the two projects.")

    manifest_path = Path.cwd() / "meta.json"
    lock_path = Path.cwd() / "lock.toml"
    if not manifest_path.exists() or not lock_path.exists():
        raise RuntimeError(ERROR_NOT_IN_PACK)

    manifest = Manifest.model_validate_json(manifest_path.read_text("utf-8"))

    included_result = asyncio.run(search(included_name, included_type))
    included_hit = resolve_hit(
        included_result.match(included_name, included_type), console
    )
    if included_hit is None:
        raise typer.Exit(code=1)

    with_result = asyncio.run(search(with_name, with_type))
    with_hit = resolve_hit(with_result.match(with_name, with_type), console)
    if with_hit is None:
        raise typer.Exit(code=1)

    if included_hit.project_id == with_hit.project_id:
        raise typer.BadParameter("A project cannot be included with itself.")

    existing = next(
        (
            rule
            for rule in manifest.includes
            if rule.included.project_id == included_hit.project_id
            and rule.with_project.project_id == with_hit.project_id
        ),
        None,
    )
    if existing is not None:
        console.print(
            f"[yellow]{included_hit.title} is already included with "
            f"{with_hit.title}.[/yellow]"
        )
        return

    manifest.includes.append(
        ProjectInclusion(
            included=ConflictProject(
                project_id=included_hit.project_id,
                name=included_hit.title,
                project_type=included_type,
            ),
            with_project=ConflictProject(
                project_id=with_hit.project_id,
                name=with_hit.title,
                project_type=with_type,
            ),
        )
    )
    save_manifest(manifest_path, manifest)

    console.print(
        f"[green]Include rule saved:[/green] include {included_hit.title} "
        f"({included_type}) with {with_hit.title} ({with_type}). "
        "Run 'packsmith resolve' to apply it."
    )
