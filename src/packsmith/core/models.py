# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

import re
from datetime import datetime
from difflib import SequenceMatcher
from enum import IntEnum
from operator import attrgetter
from typing import Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
)

FUZZY_THRESHOLD = 0.80
ERROR_NOT_IN_PACK = "Command must be ran in the modpack directory"
_NORMALIZE_RE = re.compile(r"[^a-z]+")


class Stability(IntEnum):
    RELEASE = 3
    BETA = 2
    ALPHA = 1


ProjectType = Literal[
    "mod",
    "modpack",
    "resourcepack",
    "shader",
    "datapack",
]
PackProjectType = Literal["mod", "resourcepack", "shader"]
Environment = Literal[
    "unsupported",
    "optional",
    "required",
]
DependencyType = Literal[
    "required",
    "optional",
    "incompatible",
    "embedded",
]
VersionType = Literal[
    "release",
    "beta",
    "alpha",
]
State = Literal["pending", "resolved", "failed", "conflict"]
LOCK_DEPENDENCY_GRAPH_VERSION = 2

EnvironmentValue = Literal[
    "client_only",
    "server_only",
    "dedicated_server_only",
    "client_and_server",
    "server_only_client_optional",
    "client_only_server_optional",
    "client_or_server_prefers_both",
    "client_or_server",
    "singleplayer_only",
    "unknown",
]

# Best-effort mapping from the new `environment` field (Modrinth API v2) down
# to the legacy per-side required/optional/unsupported values that the rest
# of packsmith (lockfile, .mrpack export) is built around.
#
# NOTE: server_only/singleplayer_only genuinely doesn't map cleanly - it
# "works in singleplayer" (i.e. technically runs client-side too) but for
# .mrpack purposes we treat it as server-required/client-unsupported since
# that's the dedicated-server-focused case this tool cares about.
ENVIRONMENT_TO_SIDES: dict[str, tuple[Environment, Environment]] = {
    "client_only": ("required", "unsupported"),
    "client_only_server_optional": ("required", "optional"),
    "server_only": ("unsupported", "required"),
    "dedicated_server_only": ("unsupported", "required"),
    "server_only_client_optional": ("optional", "required"),
    "client_and_server": ("required", "required"),
    "client_or_server": ("optional", "optional"),
    "client_or_server_prefers_both": ("optional", "optional"),
    "singleplayer_only": ("required", "unsupported"),
}


def environment_to_sides(env: str | None) -> tuple[Environment, Environment]:
    if env is None:
        return ("unsupported", "unsupported")
    return ENVIRONMENT_TO_SIDES.get(env, ("unsupported", "unsupported"))


PROJECT_TYPE_TO_FIELD = {
    "mod": "mods",
    "resourcepack": "resourcepacks",
    "shader": "shaderpacks",
}


def _normalize(text: str) -> str:
    return _NORMALIZE_RE.sub("", text.casefold())


def _acronym(text: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text.casefold())
    return "".join(word[0] for word in words if word)


class MatchScore(IntEnum):
    EXACT = 100
    ACRONYM = 90
    PREFIX = 70
    CONTAINS = 50
    FUZZY = 30


class BaseAPIModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Hit(BaseAPIModel):
    project_id: str = Field(
        default="", validation_alias=AliasChoices("project_id", "id")
    )
    project_type: ProjectType = "mod"
    slug: str = ""
    title: str = ""

    client_side: Environment = "unsupported"
    server_side: Environment = "unsupported"
    # New (API v2) field. Only populated on GET /project - search hits don't
    # have it yet. It's an aggregate across all versions, so prefer the
    # per-version field on ProjectVersion when you have one.
    environment: list[str] | None = None

    version_number: str | None = None

    @property
    def normalized_title(self) -> str:
        return _normalize(self.title)

    @property
    def normalized_slug(self) -> str:
        return _normalize(self.slug)

    @property
    def sides(self) -> tuple[Environment, Environment]:
        if self.environment:
            for value in self.environment:
                resolved = environment_to_sides(value)
                if resolved != ("unsupported", "unsupported"):
                    return resolved
        return self.client_side, self.server_side

    @field_validator("client_side", "server_side", mode="before")
    @classmethod
    def normalize_env(cls, v: str) -> str:
        if v not in {"required", "optional", "unsupported"}:
            return "unsupported"
        return v

    @field_validator("environment", mode="before")
    @classmethod
    def normalize_environment(cls, v: object) -> list[str] | None:
        if not isinstance(v, list):
            return None
        return [item for item in v if isinstance(item, str)]


class MatchResult(BaseModel):
    hit: Hit
    score: int = MatchScore.EXACT


class MatchResults(BaseModel):
    results: list[MatchResult] | None = None

    @property
    def best(self) -> MatchResult | None:
        return self.results[0] if self.results else None


class Search(BaseAPIModel):
    hits: list[Hit] = Field(default_factory=list)
    total_hits: int

    @property
    def found(self) -> bool:
        return self.total_hits > 0

    def match(
        self,
        name: str,
        project_type: ProjectType,
    ) -> MatchResults:
        if not self.found:
            return MatchResults()
        target = _normalize(name)
        acronym = _acronym(name)

        matches: list[MatchResult] = []

        for hit in self.hits:
            if hit.project_type != project_type:
                continue
            title = hit.normalized_title
            slug = hit.normalized_slug

            score = 0

            # Perfect match
            if target == title or target == slug:  # noqa: PLR1714, SIM109
                score = MatchScore.EXACT

            # Acronym (Entity Model Features -> emf)
            elif acronym == title or acronym == slug:  # noqa: PLR1714, SIM109
                score = MatchScore.ACRONYM

            # Prefix match (Continuity -> Continuity Reborn)
            elif title.startswith(target) or slug.startswith(target):
                score = MatchScore.PREFIX

            # Contains match (Sodium -> Sodium Extras)
            elif target in title or target in slug:
                score = MatchScore.CONTAINS

            elif (
                max(
                    SequenceMatcher(None, target, title).ratio(),
                    SequenceMatcher(None, target, slug).ratio(),
                )
                >= FUZZY_THRESHOLD
            ):
                score = MatchScore.FUZZY

            if score:
                matches.append(MatchResult(hit=hit, score=score))

        matches.sort(key=attrgetter("score"), reverse=True)
        return MatchResults(results=matches)


class Dependency(BaseAPIModel):
    project_id: str | None = None
    version_id: str | None = None
    dependency_type: DependencyType


class Hashes(BaseAPIModel):
    sha1: str
    sha512: str


class File(BaseAPIModel):
    url: str
    hashes: Hashes
    size: int
    filename: str | None = None
    primary: bool = False
    file_type: str | None = None


class ProjectVersion(BaseAPIModel):
    id: str = ""
    game_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)
    project_id: str
    version_type: VersionType
    files: list[File] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    date_published: str
    downloads: int
    version_number: str | None = None
    # New (API v2), one value per version - this is the field Modrinth
    # recommends using over the project-level aggregate on Hit.
    environment: str | None = None

    @property
    def stability(self) -> Stability:
        return Stability[self.version_type.upper()]

    @property
    def published(self) -> datetime:
        dt_str = self.date_published.replace("Z", "+00:00")
        return datetime.fromisoformat(dt_str)

    @property
    def sides(self) -> tuple[Environment, Environment] | None:
        if self.environment is None:
            return None
        resolved = environment_to_sides(self.environment)
        if resolved == ("unsupported", "unsupported"):
            return None
        return resolved


ProjectVersions = TypeAdapter(list[ProjectVersion])


class Identifier(BaseAPIModel):
    project_id: str
    name: str


class ExcludedProject(Identifier):
    project_type: ProjectType


class ConflictProject(Identifier):
    project_type: PackProjectType


class ProjectConflict(BaseModel):
    preferred: ConflictProject
    conflicting: ConflictProject


class ProjectInclusion(BaseModel):
    included: ConflictProject
    with_project: ConflictProject


class Manifest(BaseAPIModel):
    name: str
    game_version: str
    loader: str
    loader_version: str
    mods: list[Identifier] = Field(default_factory=list)
    resourcepacks: list[Identifier] = Field(default_factory=list)
    shaderpacks: list[Identifier] = Field(default_factory=list)
    excluded: list[ExcludedProject] = Field(default_factory=list)
    conflicts: list[ProjectConflict] = Field(default_factory=list)
    includes: list[ProjectInclusion] = Field(default_factory=list)


class Env(BaseAPIModel):
    client: Environment
    server: Environment


class ModPackFile(BaseAPIModel):
    path: str
    hashes: Hashes
    env: Env
    downloads: list[str] = Field(default_factory=list)
    fileSize: int | None = None  # noqa: N815


class ModPack(BaseAPIModel):
    formatVersion: int = 1  # noqa: N815
    game: str = "minecraft"
    versionId: str = "1.0.0"  # noqa: N815
    name: str
    files: list[ModPackFile] = Field(default_factory=list)
    dependencies: dict[str, str] = Field(default_factory=dict)


class LockDependency(BaseModel):
    project_id: str
    dependency_type: DependencyType = "required"


class LockPackage(BaseModel):
    project_id: str
    project_type: ProjectType | None = None
    file: File | None = None
    dependencies: list[LockDependency] = Field(default_factory=list)
    is_injected: bool = False
    state: State = "pending"
    client_side: Environment | None = None
    server_side: Environment | None = None
    attempts: int = 0
    version_number: str | None = None
    pinned_version_id: str | None = None
    pinned_by: str | None = None


class LockFile(BaseModel):
    packages: list[LockPackage] = Field(default_factory=list)
    dependency_graph_version: int = 0
