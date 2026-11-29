"""Guided-tour progress of the signed-in user. Stores ids and counters only, never user content."""

from time import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from src.infrastructure.persistence.tour_repository import TourRepository
from src.infrastructure.security.middleware import require


router = APIRouter(prefix="/api/v1/me/tours", tags=["tours"])

TourId = Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$", max_length=64)


class TourProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, le=10_000)
    status: Literal["seen", "completed", "dismissed"]
    step: int = Field(default=0, ge=0, le=100)


def _public(row):
    return {key: row[key] for key in ("tour_id", "version", "status", "step", "updated_at")}


@router.get("")
def list_tours(request: Request, actor=Depends(require())):
    with request.app.state.services.store.transaction() as db:
        return {"items": [_public(row) for row in TourRepository(db.connection).list(actor.user_id)]}


@router.put("/{tour_id}")
def save_tour(data: TourProgress, request: Request, tour_id: str = TourId, actor=Depends(require())):
    with request.app.state.services.store.transaction(write=True) as db:
        repo = TourRepository(db.connection)
        current = repo.get(actor.user_id, tour_id)
        if current and data.version < current["version"]:
            raise HTTPException(409, "A newer version of this tour was already recorded")
        return _public(repo.save(actor.user_id, tour_id, {**data.model_dump(), "updated_at": int(time())}))
