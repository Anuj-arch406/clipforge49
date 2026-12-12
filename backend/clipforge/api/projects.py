"""Projects, content profiles, and settings API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.projects.repository import ProjectRepository


class CreateProjectRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    profile_id: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class UpdateProjectRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    profile_id: str | None = None
    status: str | None = None
    settings: dict[str, Any] | None = None


class ProjectResponse(BaseModel):
    id: str
    title: str
    profile_id: str | None
    status: str
    settings_json: str
    created_at: str
    updated_at: str


class ProfileResponse(BaseModel):
    id: str
    name: str
    builtin: bool
    weights_json: str
    clip_length_min_ms: int
    clip_length_max_ms: int
    signals_json: str
    created_at: str
    updated_at: str


class SettingBody(BaseModel):
    value: Any


def create_projects_router(db_path: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["projects"], dependencies=[Depends(auth_dep)])

    def _repo():
        conn = connect(db_path)
        return ProjectRepository(conn), conn

    # Profiles -----------------------------------------------------------------

    @router.get("/profiles", response_model=list[ProfileResponse])
    def list_profiles():
        repo, conn = _repo()
        try:
            return [ProfileResponse(**p.__dict__) for p in repo.list_profiles()]
        finally:
            conn.close()

    @router.get("/profiles/{profile_id}", response_model=ProfileResponse)
    def get_profile(profile_id: str):
        repo, conn = _repo()
        try:
            p = repo.get_profile(profile_id)
            if not p:
                raise HTTPException(status_code=404, detail="Profile not found")
            return ProfileResponse(**p.__dict__)
        finally:
            conn.close()

    # Projects -----------------------------------------------------------------

    @router.get("/projects", response_model=list[ProjectResponse])
    def list_projects(status_filter: str | None = "active", limit: int = 100):
        repo, conn = _repo()
        try:
            projects = repo.list_projects(status=status_filter, limit=limit)
            return [ProjectResponse(**p.__dict__) for p in projects]
        finally:
            conn.close()

    @router.post("/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
    def create_project(body: CreateProjectRequest):
        repo, conn = _repo()
        try:
            if body.profile_id and not repo.get_profile(body.profile_id):
                raise HTTPException(status_code=400, detail="Unknown profile_id")
            project = repo.create_project(
                title=body.title,
                profile_id=body.profile_id,
                settings=body.settings,
            )
            return ProjectResponse(**project.__dict__)
        finally:
            conn.close()

    @router.get("/projects/{project_id}", response_model=ProjectResponse)
    def get_project(project_id: str):
        repo, conn = _repo()
        try:
            project = repo.get_project(project_id)
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            return ProjectResponse(**project.__dict__)
        finally:
            conn.close()

    @router.patch("/projects/{project_id}", response_model=ProjectResponse)
    def update_project(project_id: str, body: UpdateProjectRequest):
        repo, conn = _repo()
        try:
            if body.profile_id and not repo.get_profile(body.profile_id):
                raise HTTPException(status_code=400, detail="Unknown profile_id")
            if body.status and body.status not in ("active", "archived", "deleted"):
                raise HTTPException(status_code=400, detail="Invalid status")
            project = repo.update_project(
                project_id,
                title=body.title,
                profile_id=body.profile_id,
                status=body.status,
                settings=body.settings,
            )
            if not project:
                raise HTTPException(status_code=404, detail="Project not found")
            return ProjectResponse(**project.__dict__)
        finally:
            conn.close()

    @router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_project(project_id: str):
        repo, conn = _repo()
        try:
            if not repo.delete_project(project_id):
                raise HTTPException(status_code=404, detail="Project not found")
        finally:
            conn.close()

    # Settings -----------------------------------------------------------------

    @router.get("/settings")
    def get_all_settings():
        repo, conn = _repo()
        try:
            return repo.list_settings()
        finally:
            conn.close()

    @router.get("/settings/{key}")
    def get_setting(key: str):
        repo, conn = _repo()
        try:
            value = repo.get_setting(key)
            if value is None:
                raise HTTPException(status_code=404, detail="Setting not found")
            return {"key": key, "value": value}
        finally:
            conn.close()

    @router.put("/settings/{key}")
    def put_setting(key: str, body: SettingBody):
        repo, conn = _repo()
        try:
            repo.set_setting(key, body.value)
            return {"key": key, "value": body.value}
        finally:
            conn.close()

    return router
