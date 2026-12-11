# Copyright (c) 2026 Frank1o3
# SPDX-License-Identifier: MIT

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Mapping, Sequence
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

from httpx import AsyncClient, QueryParams, Response
from pydantic import BaseModel

from packsmith.core.models import (
    Hit,
    ProjectVersion,
    ProjectVersions,
    Search,
)

if TYPE_CHECKING:
    from packsmith.core.models import ProjectType

PrimitiveData = str | int | float | bool | None

QueryParamTypes = (
    QueryParams
    | Mapping[str, PrimitiveData | Sequence[PrimitiveData]]
    | list[tuple[str, PrimitiveData]]
    | tuple[tuple[str, PrimitiveData], ...]
    | str
    | bytes
) | None

logger = logging.getLogger(__name__)


class RateLimitState(BaseModel):
    limit: int | None = None
    remaining: int | None = None
    reset_after: float | None = None
    last_update: float | None = None


class ModrinthClient:
    BASE_URL = "https://api.modrinth.com/v2"

    def __init__(self) -> None:
        user_agent = f"Frank1o3/packsmith/{version('packsmith')} (https://github.com/Frank1o3/packsmith)"

        self._client = AsyncClient(
            base_url=self.BASE_URL, headers={"User-Agent": user_agent}, timeout=30.0
        )
        self.rate = RateLimitState()
        self._lock = asyncio.Lock()

    async def get(
        self,
        path: str,
        *,
        params: QueryParamTypes = None,
    ) -> Any:
        async with self._lock:
            await self._respect_rate_limit()

        resp = await self._client.get(path, params=params)
        self._update_rate_limit(resp)
        resp.raise_for_status()

        return resp.json()

    async def post(
        self,
        path: str,
        *,
        json_body: Mapping[str, Any],
        params: QueryParamTypes = None,
    ) -> Any:
        async with self._lock:
            await self._respect_rate_limit()

        resp = await self._client.post(path, params=params, json=json_body)
        self._update_rate_limit(resp)
        resp.raise_for_status()
        return resp.json()

    async def search(
        self,
        name: str,
        project_type: ProjectType,
        loader: str | None = None,
        game_version: str | None = None,
    ) -> Search:
        facets = [[f"project_type:{project_type}"]]
        if game_version:
            facets.append([f"versions:{game_version}"])
        if project_type == "mod" and loader:
            facets.append([f"categories:{loader}"])
        params = {
            "query": name,
            "limit": 15,
            "facets": json.dumps(facets),
        }
        return Search.model_validate(await self.get("/search", params=params))

    async def get_project(self, project_id: str) -> Hit:
        endpoint = f"/project/{project_id}"
        return Hit.model_validate(await self.get(endpoint))

    async def get_projects(self, project_ids: Sequence[str]) -> list[Hit]:
        """Fetch several project records in one request."""
        if not project_ids:
            return []

        projects = await self.get("/projects", params={"ids": json.dumps(project_ids)})
        return [Hit.model_validate(project) for project in projects]

    async def get_project_versions(
        self,
        project_id: str,
        *,
        loaders: list[str] | None = None,
        game_versions: list[str] | None = None,
    ) -> list[ProjectVersion]:
        params = {"include_changelog": "false"}

        if loaders:
            params["loaders"] = json.dumps(loaders)

        if game_versions:
            params["game_versions"] = json.dumps(game_versions)

        endpoint = f"/project/{project_id}/version"
        return ProjectVersions.validate_python(await self.get(endpoint, params=params))

    async def get_version(self, version_id: str) -> ProjectVersion:
        endpoint = f"/version/{version_id}"
        return ProjectVersion.model_validate(await self.get(endpoint))

    async def get_versions(self, version_ids: Sequence[str]) -> list[ProjectVersion]:
        """Fetch several version records in one request."""
        if not version_ids:
            return []

        versions = await self.get("/versions", params={"ids": json.dumps(version_ids)})
        return ProjectVersions.validate_python(versions)

    async def get_version_files(
        self, hashes: Sequence[str], *, algorithm: str = "sha1"
    ) -> dict[str, ProjectVersion]:
        """Resolve file hashes to their published version records."""
        if not hashes:
            return {}

        result = await self.post(
            "/version_files",
            json_body={"hashes": list(hashes), "algorithm": algorithm},
        )
        return {
            file_hash: ProjectVersion.model_validate(version)
            for file_hash, version in result.items()
        }

    async def get_latest_versions_from_files(
        self,
        hashes: Sequence[str],
        *,
        loaders: Sequence[str],
        game_versions: Sequence[str],
        version_types: Sequence[str] | None = None,
        algorithm: str = "sha1",
    ) -> dict[str, ProjectVersion]:
        """Find compatible updates for multiple Modrinth file hashes."""
        if not hashes:
            return {}

        body: dict[str, Any] = {
            "hashes": list(hashes),
            "algorithm": algorithm,
            "loaders": list(loaders),
            "game_versions": list(game_versions),
        }
        if version_types is not None:
            body["version_types"] = list(version_types)

        result = await self.post("/version_files/update", json_body=body)
        return {
            file_hash: ProjectVersion.model_validate(version)
            for file_hash, version in result.items()
        }

    def _update_rate_limit(self, resp: Response) -> None:
        headers = resp.headers

        self.rate.limit = self._safe_int(headers.get("X-Ratelimit-Limit"))
        self.rate.remaining = self._safe_int(headers.get("X-Ratelimit-Remaining"))

        reset = headers.get("X-Ratelimit-Reset")
        if reset is not None:
            self.rate.reset_after = self._safe_float(reset)
            self.rate.last_update = time.time()

    async def _respect_rate_limit(self) -> None:
        if (
            self.rate.remaining is not None
            and self.rate.remaining <= 0
            and self.rate.reset_after is not None
            and self.rate.last_update is not None
        ):
            wait_time = self.rate.reset_after - (time.time() - self.rate.last_update)
            if wait_time > 0:
                await asyncio.sleep(wait_time)

    async def close(self) -> None:
        await self._client.aclose()

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    @staticmethod
    def _safe_int(value: str | None) -> int | None:
        try:
            return int(value) if value is not None else None
        except ValueError:
            return None

    @staticmethod
    def _safe_float(value: str | None) -> float | None:
        try:
            return float(value) if value is not None else None
        except ValueError:
            return None
