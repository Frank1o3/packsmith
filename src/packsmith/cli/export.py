# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT


import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse
from zipfile import ZIP_DEFLATED, ZipFile

import typer

from packsmith.cli.ui import console
from packsmith.core.models import (
    Env,
    LOCK_DEPENDENCY_GRAPH_VERSION,
    LockFile,
    LockPackage,
    Manifest,
    ModPack,
    ModPackFile,
)


def load_lock(path: Path) -> LockFile:
    if path.stat().st_size == 0:
        return LockFile()

    with path.open("rb") as f:
        data = tomllib.load(f)

    return LockFile.model_validate(data)


def _get_export_path(package: LockPackage, path: Path) -> Path:
    if package.project_type == "resourcepack":
        return path / "overrides" / "resourcepacks"
    if package.project_type == "shader":
        return path / "overrides" / "shaderpacks"
    return path / "mods"


def build_pack_file(
    manifest: Manifest,
    lock: LockFile,
    *,
    side: Literal["client", "server", "both"],
) -> ModPack:
    pack = ModPack(name=manifest.name)

    exportable = {
        package.project_id: package
        for package in lock.packages
        if package.file is not None
        and package.project_type is not None
        and package.client_side is not None
        and package.server_side is not None
    }

    if side == "client":
        included_ids = {
            project_id
            for project_id, package in exportable.items()
            if package.client_side != "unsupported"
        }
        required_client_dependencies: set[str] = set()
        pending = list(included_ids)

        while pending:
            package = exportable[pending.pop()]
            for dependency in package.dependencies:
                if dependency.dependency_type != "required":
                    continue

                required_client_dependencies.add(dependency.project_id)
                if (
                    dependency.project_id in exportable
                    and dependency.project_id not in included_ids
                ):
                    included_ids.add(dependency.project_id)
                    pending.append(dependency.project_id)
    elif side == "server":
        included_ids = {
            project_id
            for project_id, package in exportable.items()
            if package.server_side != "unsupported"
        }
        required_client_dependencies = set()
    else:
        included_ids = {
            project_id
            for project_id, package in exportable.items()
            if package.client_side != "unsupported"
            or package.server_side != "unsupported"
        }
        required_client_dependencies = set()

    for package in lock.packages:
        if package.project_id not in included_ids:
            continue

        filename = (
            package.file.filename
            or Path(unquote(urlparse(package.file.url).path)).name
            or "downloaded.file"
        )
        source_path = _get_export_path(package, Path.cwd()) / filename
        path = source_path.relative_to(Path.cwd()).as_posix()
        client_environment = (
            "required"
            if package.project_id in required_client_dependencies
            else package.client_side
        )
        pack.files.append(
            ModPackFile(
                env=Env(client=client_environment, server=package.server_side),
                hashes=package.file.hashes,
                path=path.removeprefix("overrides/")
                if path.startswith("overrides/")
                else path,
                downloads=[package.file.url],
                fileSize=package.file.size,
            )
        )

    tag = "-loader" if manifest.loader == "fabric" else ""
    pack.dependencies = {
        f"{manifest.loader}{tag}": manifest.loader_version,
        "minecraft": manifest.game_version,
    }

    return pack


def export_pack(
    manifest: Manifest,
    lock: LockFile,
    side: Literal["client", "server", "both"] = "both",
) -> None:
    path = Path.cwd()

    if (
        side == "client"
        and lock.dependency_graph_version < LOCK_DEPENDENCY_GRAPH_VERSION
    ):
        console.print(
            "[yellow]Dependency edges are missing from this lock file. "
            "Run 'packsmith resolve' before exporting to include required "
            "server-side dependencies of client packages.[/yellow]"
        )

    register_file = path / "meta.json"
    pack_file = path / "modrinth.index.json"

    pack_file.touch(exist_ok=True)

    pack = build_pack_file(manifest, lock, side=side)
    pack_file.write_text(pack.model_dump_json(indent=2), encoding="UTF-8")
    tag = f"-{side}" if side != "both" else ""
    export_path = path / f"{manifest.name}{tag}.mrpack"

    with ZipFile(export_path, "w", compression=ZIP_DEFLATED) as zip_file:
        zip_file.write(pack_file, arcname="modrinth.index.json")
        zip_file.write(register_file, arcname="meta.json")

        # Create the directory structure for mods, resourcepacks, and shaderpacks
        zip_file.writestr("mods/", "")
        zip_file.writestr("overrides/resourcepacks/", "")
        zip_file.writestr("overrides/shaderpacks/", "")
        zip_file.writestr("overrides/config/", "")

        for file in pack.files:
            if file.path.startswith(("resourcepacks/", "shaderpacks/")):
                source_path = path / "overrides" / file.path
            else:
                source_path = path / file.path
            if source_path.exists():
                zip_file.write(source_path, arcname=file.path)

        # lastly, we can copy all the files found in the config dir to the zip version
        config_dir = path / "overrides" / "config"
        if config_dir.exists():
            for config_file in config_dir.rglob("*"):
                if config_file.is_file():
                    arcname = f"overrides/config/{config_file.relative_to(config_dir)}"
                    zip_file.write(config_file, arcname=arcname)
    msg = side if side != "both" else "client and server"
    console.print(f"[green]Exported {msg} modpack:[/green] {export_path.name}")


def export(
    *,
    client: bool = typer.Option(
        default=False,
        help="Export a client-only modpack (excludes server-only packages).",
    ),
    server: bool = typer.Option(
        default=False,
        help="Export a server-only modpack (excludes client-only packages).",
    ),
) -> None:
    side: Literal["client", "server", "both"]
    if client and not server:
        side = "client"
    elif server and not client:
        side = "server"
    else:
        side = "both"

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

    export_pack(manifest, lock, side=side)
