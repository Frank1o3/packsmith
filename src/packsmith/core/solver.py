# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

import asyncio
import os
from datetime import timedelta

from packsmith.api import ModrinthClient
from packsmith.cli.ui import console
from packsmith.core.models import (
    ConflictProject,
    Dependency,
    DependencyType,
    Hit,
    Identifier,
    LOCK_DEPENDENCY_GRAPH_VERSION,
    LockDependency,
    LockFile,
    LockPackage,
    Manifest,
    PackProjectType,
    ProjectInclusion,
    PROJECT_TYPE_TO_FIELD,
    ProjectType,
    ProjectVersion,
    Stability,
    VersionType,
)

MAX_CONCURRENT_REQUESTS = 5
LIMIT_ATTEMPTS = 3
IRIS_PROJECT_ID = "YL57xq9U"
SODIUM_PROJECT_ID = "AANobbMI"

DependencyRef = tuple[str, ProjectType | None, str | None, DependencyType]


class Resolver:
    def __init__(
        self,
        manifest: Manifest,
        *,
        include_optional: bool = False,
        priority_override: VersionType | None = None,
    ) -> None:
        self.manifest = manifest
        self.include_optional = include_optional
        self.priority_override = priority_override
        self.debug = os.getenv("DEBUG", "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self.excluded_project_ids = {
            project.project_id for project in manifest.excluded
        }
        self.conflict_overrides = {
            rule.conflicting.project_id: rule.preferred
            for rule in manifest.conflicts
        }
        self.conflicting_projects = {
            rule.conflicting.project_id: rule.conflicting
            for rule in manifest.conflicts
        }
        self.inclusion_rules_by_trigger: dict[str, list[ProjectInclusion]] = {}
        for rule in manifest.includes:
            self.inclusion_rules_by_trigger.setdefault(
                rule.with_project.project_id, []
            ).append(rule)
        explicitly_added_iris = any(
            project.project_id == IRIS_PROJECT_ID for project in manifest.mods
        )
        self.suppress_implicit_iris = (
            not manifest.shaderpacks and not explicitly_added_iris
        )
        self.client = ModrinthClient()
        self.semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

        self.cache: dict[str, list[ProjectVersion]] = {}
        self.project_cache: dict[str, Hit | None] = {}
        self.version_cache: dict[str, ProjectVersion | None] = {}
        self.package_index: dict[str, LockPackage] = {}

        self.incompatibilities: dict[str, set[str]] = {}
        self.root_projects: set[str] = set()

        # Human-readable notices (e.g. conflicting version pins) collected
        # during resolution for the CLI to display.
        self.warnings: list[str] = []
        self.compatibility_notices: set[str] = set()
        self.conflict_notices: set[str] = set()
        self.include_notices: set[str] = set()

    # -------------------------
    # Fetching
    # -------------------------

    async def _fetch_project(self, project_id: str) -> Hit | None:
        if project_id in self.project_cache:
            return self.project_cache[project_id]

        try:
            async with self.semaphore:
                hit = await self.client.get_project(project_id)
        except Exception:  # noqa: BLE001
            return None

        self.project_cache[project_id] = hit
        return hit

    async def _fetch_versions(
        self, project_id: str, project_type: ProjectType | None
    ) -> list[ProjectVersion] | None:
        if project_id in self.cache:
            return self.cache[project_id]

        if project_type == "mod":
            loaders = [self.manifest.loader]
        elif project_type == "shader":
            loaders = ["iris", "optifine", "minecraft"]
        else:
            # datapack / shader / resourcepack fallback
            loaders = ["minecraft", self.manifest.loader]

        try:
            async with self.semaphore:
                versions = await self.client.get_project_versions(
                    project_id,
                    loaders=loaders,
                    game_versions=[self.manifest.game_version],
                )
        except Exception:  # noqa: BLE001
            return None

        self.cache[project_id] = versions
        return versions

    async def _fetch_version(self, version_id: str) -> ProjectVersion | None:
        if version_id in self.version_cache:
            return self.version_cache[version_id]

        try:
            async with self.semaphore:
                version = await self.client.get_version(version_id)
        except Exception:  # noqa: BLE001
            self.version_cache[version_id] = None
            return None

        self.version_cache[version_id] = version
        return version

    async def _compatible_with_pinned_dependencies(
        self, versions: list[ProjectVersion]
    ) -> list[ProjectVersion]:
        pinned_projects = {
            project_id: package.pinned_version_id
            for project_id, package in self.package_index.items()
            if package.pinned_version_id is not None
        }
        if not pinned_projects:
            return versions

        dependency_version_ids = list(
            dict.fromkeys(
                dependency.version_id
                for version in versions
                for dependency in version.dependencies
                if dependency.version_id
                and dependency.version_id not in self.version_cache
                and (
                    dependency.project_id is None
                    or dependency.project_id in pinned_projects
                )
            )
        )
        for start in range(0, len(dependency_version_ids), 50):
            batch = dependency_version_ids[start : start + 50]
            try:
                async with self.semaphore:
                    fetched = await self.client.get_versions(batch)
            except Exception:  # noqa: BLE001
                fetched = []

            returned_ids = set()
            for version in fetched:
                if version.id:
                    self.version_cache[version.id] = version
                    returned_ids.add(version.id)
            for version_id in batch:
                if version_id not in returned_ids:
                    self.version_cache[version_id] = None

        compatible = []
        for version in versions:
            version_pins: dict[str, set[str]] = {}
            for dependency in version.dependencies:
                if not dependency.version_id:
                    continue
                pinned_version = self.version_cache.get(dependency.version_id)
                project_id = (
                    pinned_version.project_id if pinned_version else None
                ) or dependency.project_id
                if project_id in pinned_projects:
                    version_pins.setdefault(project_id, set()).add(
                        dependency.version_id
                    )

            # Modrinth can list several exact version IDs for the same
            # dependency project as alternatives. A candidate is compatible
            # when it offers the already pinned version among those choices.
            satisfies_pins = all(
                pinned_version_id in version_pins.get(project_id, set())
                for project_id, pinned_version_id in pinned_projects.items()
                if project_id in version_pins
            )
            if satisfies_pins:
                compatible.append(version)

        return compatible

    async def _display_name(self, project_id: str) -> str:
        hit = await self._fetch_project(project_id)
        if hit and hit.title:
            return hit.title
        return project_id

    def _preferred_conflict_for(self, project_id: str) -> ConflictProject | None:
        preferred: ConflictProject | None = None
        visited = {project_id}
        while project_id in self.conflict_overrides:
            preferred = self.conflict_overrides[project_id]
            project_id = preferred.project_id
            if project_id in visited:
                return None
            visited.add(project_id)
        return preferred

    def _record_conflict_substitution(
        self, conflicting_id: str, preferred: ConflictProject
    ) -> None:
        conflicting = self.conflicting_projects.get(conflicting_id)
        if conflicting is not None:
            self.conflict_notices.add(
                f"Using {preferred.name} ({preferred.project_type}) instead of "
                f"{conflicting.name} ({conflicting.project_type}) per conflict rule."
            )

    def _apply_conflict_roots(self, lock: LockFile) -> bool:
        if not self.conflict_overrides:
            return False

        manifest_changed = False
        additions: dict[str, ConflictProject] = {}
        root_lists = (
            self.manifest.mods,
            self.manifest.resourcepacks,
            self.manifest.shaderpacks,
        )
        for root_list in root_lists:
            kept = []
            for root in root_list:
                preferred = self._preferred_conflict_for(root.project_id)
                if (
                    preferred is None
                    or preferred.project_id in self.excluded_project_ids
                ):
                    kept.append(root)
                    continue
                self._record_conflict_substitution(root.project_id, preferred)
                manifest_changed = True
                additions[preferred.project_id] = preferred
            root_list[:] = kept

        for preferred in additions.values():
            field_name = PROJECT_TYPE_TO_FIELD[preferred.project_type]
            target_roots = getattr(self.manifest, field_name)
            if not any(
                root.project_id == preferred.project_id for root in target_roots
            ):
                target_roots.append(
                    Identifier(project_id=preferred.project_id, name=preferred.name)
                )

        self._reset_lock_to_manifest_roots(lock)
        return manifest_changed

    def _reset_lock_to_manifest_roots(self, lock: LockFile) -> None:
        root_types: dict[str, PackProjectType] = {
            root.project_id: project_type
            for project_type, roots in (
                ("mod", self.manifest.mods),
                ("resourcepack", self.manifest.resourcepacks),
                ("shader", self.manifest.shaderpacks),
            )
            for root in roots
        }
        retained = [
            package
            for package in lock.packages
            if package.is_injected or package.project_id in root_types
        ]
        for package in retained:
            if package.is_injected:
                continue
            package.project_type = root_types[package.project_id]
            package.state = "pending"
            package.attempts = 0
            package.dependencies.clear()
            package.pinned_version_id = None
            package.pinned_by = None

        lock.packages = retained
        existing_ids = {package.project_id for package in lock.packages}
        for project_id, project_type in root_types.items():
            if project_id not in existing_ids:
                lock.packages.append(
                    LockPackage(project_id=project_id, project_type=project_type)
                )

    # -------------------------
    # Version selection
    # -------------------------

    @staticmethod
    def _select_version(
        versions: list[ProjectVersion],
        priority_override: VersionType | None = None,
    ) -> ProjectVersion | None:
        if not versions:
            return None

        stability_window_days = 14

        # Sort newest → oldest
        versions_sorted = sorted(versions, key=lambda v: v.published, reverse=True)

        latest = versions_sorted[0]
        if priority_override == latest.version_type:
            return latest

        window_start = latest.published - timedelta(days=stability_window_days)

        # --- Case 1: latest is RELEASE ---
        if latest.stability == Stability.RELEASE:
            return latest

        # --- Case 2: latest is BETA ---
        if latest.stability == Stability.BETA:
            return latest

        # --- Case 3: latest is ALPHA ---
        if latest.stability == Stability.ALPHA:
            # Look for BETA in window
            beta_candidates = [
                v
                for v in versions_sorted
                if v.stability == Stability.BETA and v.published >= window_start
            ]

            if beta_candidates:
                return max(beta_candidates, key=lambda v: v.published)

            # Look for RELEASE in window
            release_candidates = [
                v
                for v in versions_sorted
                if v.stability == Stability.RELEASE and v.published >= window_start
            ]

            if release_candidates:
                return max(release_candidates, key=lambda v: v.published)

            return latest

        return latest  # fallback safety

    # -------------------------
    # Conflict system
    # -------------------------

    def _register_incompatibility(self, a: str, b: str) -> None:
        self.incompatibilities.setdefault(a, set()).add(b)
        self.incompatibilities.setdefault(b, set()).add(a)

    def _is_conflict(self, project_id: str, seen: set[str]) -> bool:
        conflicts = self.incompatibilities.get(project_id, set())
        return any(p in seen for p in conflicts)

    # -------------------------
    # Pin reconciliation
    # -------------------------

    async def _reconcile_pin(
        self, existing: LockPackage, incoming_version_id: str, *, requested_by: str
    ) -> None:
        current_id = existing.pinned_version_id

        if current_id is None:
            existing.pinned_version_id = incoming_version_id
            existing.pinned_by = requested_by
            existing.state = "pending"
            existing.attempts = 0
            return

        if current_id == incoming_version_id:
            return

        dep_name = await self._display_name(existing.project_id)
        current_by_name = (
            await self._display_name(existing.pinned_by)
            if existing.pinned_by
            else "an earlier dependent"
        )
        incoming_by_name = await self._display_name(requested_by)
        existing.state = "conflict"
        existing.attempts = 0
        self.warnings.append(
            f"'{dep_name}' has conflicting exact version requirements: "
            f"version {current_id} from '{current_by_name}' and version "
            f"{incoming_version_id} from '{incoming_by_name}'."
        )

    # -------------------------
    # Dependency processing
    # -------------------------

    async def _filter_dependency_ids(
        self,
        dependencies: list[Dependency],
        current_project: str,
    ) -> list[DependencyRef]:
        selected = [
            dep
            for dep in dependencies
            if (
                dep.project_id not in self.excluded_project_ids
                or dep.project_id in self.conflict_overrides
            )
            and not (
                self.suppress_implicit_iris and dep.project_id == IRIS_PROJECT_ID
            )
            and dep.dependency_type not in {"embedded"}
            and (dep.dependency_type != "optional" or self.include_optional)
        ]

        # Version IDs are exact pins. Resolve all pins for this version in a
        # single API call instead of making one request for every dependency.
        missing_version_ids = list(
            dict.fromkeys(
                dep.version_id
                for dep in selected
                if dep.version_id and dep.version_id not in self.version_cache
            )
        )
        for start in range(0, len(missing_version_ids), 50):
            batch = missing_version_ids[start : start + 50]
            try:
                async with self.semaphore:
                    versions = await self.client.get_versions(batch)
            except Exception:  # noqa: BLE001
                versions = []

            returned_ids = set()
            for version in versions:
                if version.id:
                    self.version_cache[version.id] = version
                    returned_ids.add(version.id)
            for version_id in batch:
                if version_id not in returned_ids:
                    self.version_cache[version_id] = None

        dependencies_by_project: dict[str, list[Dependency]] = {}
        for dep in selected:
            version = self.version_cache.get(dep.version_id) if dep.version_id else None
            project_id = (version.project_id if version else None) or dep.project_id
            if not project_id:
                continue

            if dep.dependency_type == "incompatible":
                self._register_incompatibility(current_project, project_id)
                continue

            preferred = self._preferred_conflict_for(project_id)
            if (
                preferred is not None
                and preferred.project_id not in self.excluded_project_ids
            ):
                self._record_conflict_substitution(project_id, preferred)
                project_id = preferred.project_id
            elif project_id in self.excluded_project_ids:
                continue
            if project_id in self.excluded_project_ids:
                continue
            if self.suppress_implicit_iris and project_id == IRIS_PROJECT_ID:
                continue

            dependencies_by_project.setdefault(project_id, []).append(dep)

        missing_project_ids = list(
            dict.fromkeys(
                project_id
                for project_id in dependencies_by_project
                if project_id not in self.project_cache
            )
        )
        for start in range(0, len(missing_project_ids), 50):
            batch = missing_project_ids[start : start + 50]
            try:
                async with self.semaphore:
                    projects = await self.client.get_projects(batch)
            except Exception:  # noqa: BLE001
                projects = []

            returned_ids = set()
            for project in projects:
                if project.project_id:
                    self.project_cache[project.project_id] = project
                    returned_ids.add(project.project_id)
            for project_id in batch:
                if project_id not in returned_ids:
                    self.project_cache[project_id] = None

        resolved: list[DependencyRef] = []
        for project_id, project_dependencies in dependencies_by_project.items():
            version_candidates = [
                self.version_cache[dependency.version_id]
                for dependency in project_dependencies
                if dependency.version_id
                and self.version_cache.get(dependency.version_id) is not None
            ]
            compatible_candidates = [
                version
                for version in version_candidates
                if version.project_id == project_id
                and version.files
                and (
                    not version.game_versions
                    or self.manifest.game_version in version.game_versions
                )
                and (
                    not version.loaders
                    or self.manifest.loader in version.loaders
                    or "minecraft" in version.loaders
                )
            ]

            # Modrinth can list several version IDs for one dependency project.
            # Treat those IDs as compatible choices and select the preferred
            # one that matches this pack, rather than imposing every ID at once.
            existing_package = self.package_index.get(project_id)
            selected_version = None
            if existing_package and existing_package.pinned_version_id:
                selected_version = next(
                    (
                        version
                        for version in compatible_candidates
                        if version.id == existing_package.pinned_version_id
                    ),
                    None,
                )
            if selected_version is None and compatible_candidates:
                selected_version = self._select_version(
                    compatible_candidates, self.priority_override
                )
            dependency_type: DependencyType = (
                "required"
                if any(
                    dependency.dependency_type == "required"
                    for dependency in project_dependencies
                )
                else "optional"
            )
            project = self.project_cache[project_id]
            resolved.append(
                (
                    project_id,
                    project.project_type if project else None,
                    selected_version.id if selected_version else None,
                    dependency_type,
                )
            )

        for rule in self.inclusion_rules_by_trigger.get(current_project, []):
            included = rule.included
            preferred = self._preferred_conflict_for(included.project_id)
            if (
                preferred is not None
                and preferred.project_id not in self.excluded_project_ids
            ):
                included_id = preferred.project_id
                included_type = preferred.project_type
                included_name = preferred.name
            elif included.project_id in self.excluded_project_ids:
                continue
            else:
                included_id = included.project_id
                included_type = included.project_type
                included_name = included.name

            if self.suppress_implicit_iris and included_id == IRIS_PROJECT_ID:
                continue

            existing_index = next(
                (
                    index
                    for index, dependency in enumerate(resolved)
                    if dependency[0] == included_id
                ),
                None,
            )
            if existing_index is not None:
                dependency = resolved[existing_index]
                resolved[existing_index] = (
                    dependency[0],
                    dependency[1] or included_type,
                    dependency[2],
                    "required",
                )
            else:
                resolved.append(
                    (included_id, included_type, None, "required")
                )

            self.include_notices.add(
                f"Including {included_name} ({included_type}) with "
                f"{rule.with_project.name} ({rule.with_project.project_type})."
            )

        return resolved

    @staticmethod
    def _record_dependency(
        package: LockPackage, project_id: str, dependency_type: DependencyType
    ) -> None:
        for dependency in package.dependencies:
            if dependency.project_id == project_id:
                if dependency_type == "required":
                    dependency.dependency_type = "required"
                return
        package.dependencies.append(
            LockDependency(project_id=project_id, dependency_type=dependency_type)
        )

    # -------------------------
    # Package resolution
    # -------------------------

    @staticmethod
    def _populate_package_fields(
        package: LockPackage, hit: Hit, version: ProjectVersion | None
    ) -> None:
        if package.project_type is None:
            package.project_type = hit.project_type

        client_side, server_side = (version.sides if version else None) or hit.sides
        if package.client_side is None:
            package.client_side = client_side
        if package.server_side is None:
            package.server_side = server_side
        if package.version_number is None:
            package.version_number = hit.version_number

    async def _resolve_wanted_version(
        self, package: LockPackage
    ) -> ProjectVersion | None:
        if package.pinned_version_id:
            return await self._fetch_version(package.pinned_version_id)

        versions = await self._fetch_versions(package.project_id, package.project_type)
        if not versions:
            return None
        compatible_versions = await self._compatible_with_pinned_dependencies(
            versions
        )
        candidates = compatible_versions or versions
        selected = self._select_version(candidates, self.priority_override)
        if selected and len(compatible_versions) < len(versions):
            for dependency in selected.dependencies:
                if not dependency.version_id:
                    continue
                pinned_version = self.version_cache.get(dependency.version_id)
                project_id = (
                    pinned_version.project_id if pinned_version else None
                ) or dependency.project_id
                package_pin = self.package_index.get(project_id or "")
                if (
                    package_pin is None
                    or package_pin.pinned_version_id != dependency.version_id
                ):
                    continue

                project_name = await self._display_name(package.project_id)
                dependency_name = await self._display_name(package_pin.project_id)
                source_name = (
                    await self._display_name(package_pin.pinned_by)
                    if package_pin.pinned_by
                    else "another dependency"
                )
                pin_version = (
                    package_pin.version_number or package_pin.pinned_version_id
                )
                self.compatibility_notices.add(
                    f"Selected {project_name} {selected.version_number or selected.id} "
                    f"compatible with pinned {dependency_name} {pin_version} "
                    f"requested by {source_name}."
                )
        return selected

    async def _resolve_package(self, package: LockPackage) -> list[DependencyRef]:
        package.attempts += 1

        if package.attempts > LIMIT_ATTEMPTS:
            package.state = "failed"
            return []

        wanted = await self._resolve_wanted_version(package)

        if wanted is None:
            package.state = "pending"
            return []

        if not wanted.files:
            package.state = "failed"
            return []

        if package.project_type == "mod":
            hit = await self._fetch_project(package.project_id)
            if hit is not None:
                self._populate_package_fields(package, hit, wanted)
        elif package.client_side is None or package.server_side is None:
            client_side, server_side = wanted.sides or ("required", "unsupported")
            if package.client_side is None:
                package.client_side = client_side
            if package.server_side is None:
                package.server_side = server_side

        package.file = wanted.files[0]
        package.state = "resolved"
        package.version_number = wanted.version_number
        package.dependencies.clear()

        return await self._filter_dependency_ids(
            wanted.dependencies,
            package.project_id,
        )

    # -------------------------
    # Batch resolution
    # -------------------------

    async def _resolve_batch(
        self, pending_packages: list[LockPackage], seen: set[str]
    ) -> list[LockPackage]:
        tasks = [self._resolve_package(pkg) for pkg in pending_packages]
        results = await asyncio.gather(*tasks)

        new_packages: list[LockPackage] = []

        for pkg, dep_ids in zip(pending_packages, results, strict=False):
            if self.debug and dep_ids:
                project_ids = {pkg.project_id}
                project_ids.update(dependency[0] for dependency in dep_ids)
                names = await asyncio.gather(
                    *(self._display_name(project_id) for project_id in project_ids)
                )
                display_names = dict(zip(project_ids, names, strict=True))

            for (
                project_id,
                project_type,
                pinned_version_id,
                dependency_type,
            ) in dep_ids:
                if self.debug:
                    source_name = display_names.get(pkg.project_id, pkg.project_id)
                    dependency_name = display_names.get(project_id, project_id)
                    console.print(
                        f"[dim]Dependency: {dependency_name} referenced by "
                        f"{source_name} ({dependency_type})[/dim]"
                    )
                if project_id in self.excluded_project_ids:
                    continue

                if self._is_conflict(project_id, seen):
                    if project_id in self.root_projects:
                        # root vs root conflict → mark
                        pkg.state = "conflict"
                    # dependency loses → skip
                    continue

                self._record_dependency(pkg, project_id, dependency_type)

                existing = self.package_index.get(project_id)

                if existing is not None:
                    iris_is_prioritized = (
                        project_id == IRIS_PROJECT_ID
                        and bool(self.manifest.shaderpacks)
                    )
                    if pinned_version_id and not iris_is_prioritized:
                        await self._reconcile_pin(
                            existing, pinned_version_id, requested_by=pkg.project_id
                        )
                    continue

                seen.add(project_id)

                new_pkg = LockPackage(
                    project_id=project_id,
                    project_type=project_type,
                    state="pending",
                    pinned_version_id=pinned_version_id,
                    pinned_by=pkg.project_id if pinned_version_id else None,
                )
                self.package_index[project_id] = new_pkg
                new_packages.append(new_pkg)

        return new_packages

    # -------------------------
    # Layers
    # -------------------------

    def _prune_excluded(self, lock: LockFile) -> bool:
        if not self.excluded_project_ids and not self.suppress_implicit_iris:
            return False

        manifest_changed = False
        original_packages = lock.packages
        lock.packages = [
            package
            for package in original_packages
            if package.project_id not in self.excluded_project_ids
            and not (
                self.suppress_implicit_iris
                and package.project_id == IRIS_PROJECT_ID
            )
        ]

        for package in lock.packages:
            dependencies = [
                dependency
                for dependency in package.dependencies
                if dependency.project_id not in self.excluded_project_ids
            ]
            if self.suppress_implicit_iris:
                dependencies = [
                    dependency
                    for dependency in dependencies
                    if dependency.project_id != IRIS_PROJECT_ID
                ]
            if len(dependencies) != len(package.dependencies):
                package.dependencies = dependencies

        root_lists = (
            self.manifest.mods,
            self.manifest.resourcepacks,
            self.manifest.shaderpacks,
        )
        for root_list in root_lists:
            roots = [
                root
                for root in root_list
                if root.project_id not in self.excluded_project_ids
            ]
            if len(roots) != len(root_list):
                root_list[:] = roots
                manifest_changed = True

        if lock.dependency_graph_version >= LOCK_DEPENDENCY_GRAPH_VERSION:
            packages_by_id = {
                package.project_id: package for package in lock.packages
            }
            reachable = {
                project.project_id
                for roots in (
                    self.manifest.mods,
                    self.manifest.resourcepacks,
                    self.manifest.shaderpacks,
                )
                for project in roots
            }
            if (
                self.manifest.shaderpacks
                and IRIS_PROJECT_ID not in self.excluded_project_ids
            ):
                reachable.add(IRIS_PROJECT_ID)
            reachable.update(
                package.project_id
                for package in lock.packages
                if package.is_injected
            )
            pending = list(reachable)

            while pending:
                package = packages_by_id.get(pending.pop())
                if package is None:
                    continue
                for dependency in package.dependencies:
                    project_id = dependency.project_id
                    if (
                        project_id in packages_by_id
                        and project_id not in reachable
                        and project_id not in self.excluded_project_ids
                    ):
                        reachable.add(project_id)
                        pending.append(project_id)

            retained_packages = [
                package
                for package in lock.packages
                if package.project_id in reachable
            ]
            if len(retained_packages) != len(lock.packages):
                lock.packages = retained_packages

        return manifest_changed

    @staticmethod
    def _get_pending_packages(lock: LockFile) -> list[LockPackage]:
        return [pkg for pkg in lock.packages if pkg.state == "pending"]

    def _sync_package_index(self, lock: LockFile) -> None:
        self.package_index = {pkg.project_id: pkg for pkg in lock.packages}

    async def first_layer(self, lock: LockFile) -> bool:
        conflict_manifest_changed = self._apply_conflict_roots(lock)
        if self.inclusion_rules_by_trigger and not self.conflict_overrides:
            self._reset_lock_to_manifest_roots(lock)
        pruned = self._prune_excluded(lock) or conflict_manifest_changed
        self.root_projects = {pkg.project_id for pkg in lock.packages}
        self._sync_package_index(lock)

        seen = set(self.root_projects)

        # Shader packs need Iris. Resolve Iris and its exact Sodium pin before
        # other mods so their version selection can honor that pin.
        prioritize_iris = bool(
            self.manifest.shaderpacks
            and IRIS_PROJECT_ID not in self.excluded_project_ids
        )
        if prioritize_iris:
            iris = self.package_index.get(IRIS_PROJECT_ID)
            if iris is None:
                iris = LockPackage(project_id=IRIS_PROJECT_ID, project_type="mod")
                lock.packages.insert(0, iris)
                self.package_index[IRIS_PROJECT_ID] = iris
                seen.add(IRIS_PROJECT_ID)
            else:
                iris.state = "pending"
                iris.attempts = 0
                iris.pinned_version_id = None
                iris.pinned_by = None
                iris.dependencies.clear()

            sodium = self.package_index.get(SODIUM_PROJECT_ID)
            if sodium is not None:
                sodium.state = "pending"
                sodium.attempts = 0
                sodium.pinned_version_id = None
                sodium.pinned_by = None

            new_packages = await self._resolve_batch([iris], seen)
            lock.packages.extend(new_packages)

            sodium = self.package_index.get(SODIUM_PROJECT_ID)
            if sodium is not None and sodium.state == "pending":
                new_packages = await self._resolve_batch([sodium], seen)
                lock.packages.extend(new_packages)

        pending = self._get_pending_packages(lock)
        if prioritize_iris:
            pending = [
                package
                for package in pending
                if package.project_id not in {IRIS_PROJECT_ID, SODIUM_PROJECT_ID}
            ]

        if not pending:
            return pruned

        new_pkgs = await self._resolve_batch(pending, seen)
        lock.packages.extend(new_pkgs)
        return pruned

    async def second_layer(self, lock: LockFile) -> None:
        self._sync_package_index(lock)
        seen = {pkg.project_id for pkg in lock.packages}

        while True:
            pending = self._get_pending_packages(lock)
            if not pending:
                break

            new_pkgs = await self._resolve_batch(pending, seen)
            lock.packages.extend(new_pkgs)
