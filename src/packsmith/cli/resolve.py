# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

import asyncio
import sys
import tomllib
from pathlib import Path

import tomli_w
import typer

from packsmith.cli.ui import console
from packsmith.core.models import (
    LOCK_DEPENDENCY_GRAPH_VERSION,
    LockFile,
    Manifest,
    VersionType,
)
from packsmith.core.solver import Resolver


def load_lock(path: Path) -> LockFile:
    if path.stat().st_size == 0:
        return LockFile()

    with path.open("rb") as f:
        data = tomllib.load(f)

    return LockFile.model_validate(data)


def save_lock(path: Path, lock: LockFile) -> None:
    with path.open("wb") as f:
        tomli_w.dump(lock.model_dump(exclude_none=True), f)


def resolve(  # noqa: C901
    *,
    include_optional: bool = typer.Option(
        default=False,
        help="Include optional dependencies during resolution.",
    ),
    priority: bool = typer.Option(
        False,
        "--priority",
        help="Enable an explicit release-channel priority override.",
    ),
    priority_override: VersionType | None = typer.Option(
        None,
        "--override",
        help=(
            "Release channel to prefer when it is the newest compatible version."
        ),
    ),
) -> None:
    """Resolve all dependencies for the current modpack."""
    path = Path.cwd()
    register_file = path / "meta.json"
    lock_file = path / "lock.toml"

    if not register_file.exists():
        console.print(
            "[red]Error:[/red] Not inside a Packsmith project (meta.json not found)."
        )
        raise typer.Exit(code=1)

    if not lock_file.exists():
        console.print("[red]Error:[/red] Missing lock file.")
        raise typer.Exit(code=1)

    manifest = Manifest.model_validate_json(register_file.read_text("UTF-8"))
    lock = load_lock(lock_file)

    if priority != (priority_override is not None):
        raise typer.BadParameter(
            "Use --priority together with --override release|beta|alpha."
        )

    if lock.dependency_graph_version < LOCK_DEPENDENCY_GRAPH_VERSION:
        root_project_ids = {
            project.project_id
            for roots in (manifest.mods, manifest.resourcepacks, manifest.shaderpacks)
            for project in roots
        }
        migrated_packages = []
        for package in lock.packages:
            synthetic_id = len(package.project_id) == 16 and all(
                char in "0123456789abcdef" for char in package.project_id.lower()
            )
            if package.is_injected or synthetic_id:
                package.dependencies.clear()
                if package.file is not None:
                    package.state = "resolved"
                    package.attempts = 1
                migrated_packages.append(package)
                continue

            if package.project_id not in root_project_ids:
                continue

            package.dependencies.clear()
            package.state = "pending"
            package.attempts = 0
            package.pinned_version_id = None
            package.pinned_by = None
            migrated_packages.append(package)
        lock.packages = migrated_packages

    resolver = Resolver(
        manifest,
        include_optional=include_optional,
        priority_override=priority_override,
    )

    async def _write_lock() -> None:
        await asyncio.to_thread(save_lock, lock_file, lock)

    async def _run() -> None:
        try:
            console.print("Resolving root packages...")
            exclusions_applied = await resolver.first_layer(lock)
            if exclusions_applied:
                await asyncio.to_thread(
                    register_file.write_text,
                    manifest.model_dump_json(indent=2),
                    encoding="utf-8",
                )
                console.print("Applied manifest rules to the pack.")

            console.print("Writing lock file...")
            await _write_lock()

            console.print("Resolving dependency graph...")
            await resolver.second_layer(lock)
            lock.dependency_graph_version = LOCK_DEPENDENCY_GRAPH_VERSION

            console.print("Writing lock file...")
            await _write_lock()
        finally:
            await resolver.client.close()

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:
        console.print("\n[yellow]Resolution interrupted by user.[/yellow]")
        sys.exit(130)

    # Compute summary directly from lock file states
    resolved = sum(1 for pkg in lock.packages if pkg.state == "resolved")
    failed = sum(1 for pkg in lock.packages if pkg.state == "failed")
    pending = sum(1 for pkg in lock.packages if pkg.state == "pending")

    console.print("\n[bold green]✓ Dependency resolution complete[/bold green]\n")
    console.print(f"Resolved packages : {resolved}")
    console.print(f"Failed packages   : {failed}")
    console.print(f"Pending packages  : {pending}")

    if resolver.warnings:
        console.print("\n[bold yellow]Warnings:[/bold yellow]")
        for warning in resolver.warnings:
            console.print(f"  • {warning}")

    if resolver.compatibility_notices:
        console.print("\n[bold cyan]Compatible version selections:[/bold cyan]")
        for notice in sorted(resolver.compatibility_notices):
            console.print(f"  • {notice}")

    if resolver.conflict_notices:
        console.print("\n[bold cyan]Conflict substitutions:[/bold cyan]")
        for notice in sorted(resolver.conflict_notices):
            console.print(f"  • {notice}")

    if resolver.include_notices:
        console.print("\n[bold cyan]Included projects:[/bold cyan]")
        for notice in sorted(resolver.include_notices):
            console.print(f"  • {notice}")

    if failed > 0:
        console.print(
            "\n[bold yellow]Warning: The following packages failed to "
            "resolve:[/bold yellow]"
        )
        for pkg in lock.packages:
            if pkg.state == "failed":
                console.print(f"  • {pkg.project_id}")
