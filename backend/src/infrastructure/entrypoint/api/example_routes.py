"""Example project: a ready-made, already calculated design cloned into the caller's account.

It is built from fixed data through the same persistence and queue path as a user's own
design (designs repository + potential calculation); it never calls the agent, so it spends no tokens.
"""

from time import time
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request

from src.application.use_cases import potential_calculations
from src.infrastructure.entrypoint.api.artifact_routes import design_status, snapshot
from src.infrastructure.entrypoint.api.schemas import GroundingArtifactRequest, PotentialCalculationRequest
from src.infrastructure.entrypoint.worker import tasks
from src.infrastructure.security.middleware import require

router = APIRouter(prefix="/api/v1/examples", tags=["ejemplos"])

EXAMPLE_KEY = "substation-40x30"
EXAMPLE_NAME = "Ejemplo · Subestación 40 × 30 m"
EXAMPLE_DESCRIPTION = ("Proyecto de ejemplo ya diseñado y calculado: subestación de 40 × 30 m, suelo de 100 Ω·m, "
                       "falla de 2 kA durante 0,5 s y malla de cobre. Puedes explorarlo y modificarlo sin riesgo.")
# Marker stored in the (otherwise unused by the API) project attachments list: no migration needed.
EXAMPLE_MARKER = {"name": "Proyecto de ejemplo", "kind": "example", "key": EXAMPLE_KEY}

EXAMPLE_ARTIFACT = {
    "name": "Malla de la subestación 40 × 30 m",
    "geometry": {"length_m": 40, "width_m": 30, "burial_depth_m": 0.5,
                 "conductor_spacing_x_m": 5, "conductor_spacing_y_m": 5,
                 "rods_count": 0, "rod_length_m": 2.4},
    "soil_layers": [{"resistivity_ohm_m": 100}],
    "fault": {"current_a": 2000, "clearing_time_s": 0.5},  # a modest fault so the example ends in «Cumple»
    "conductor": {"material_id": "copper_hard_drawn"},
}


def is_example(project: dict) -> bool:
    return any(isinstance(item, dict) and item.get("kind") == "example" and item.get("key") == EXAMPLE_KEY
               for item in project.get("attachments") or [])


@router.post("/proyecto")
def open_or_create_example(request: Request, actor=Depends(require("designs:write"))):
    """Return the caller's example project, creating and calculating it the first time (idempotent)."""
    store = request.app.state.services.store
    calculation = None
    with store.transaction(write=True) as db:
        existing = next((p for p in db.many("projects", owner_id=actor.user_id, limit=500) if is_example(p)), None)
        if existing:
            return {"created": False, "project": {**existing, "design_status": design_status(db, existing["id"])}}
        now = int(time())
        project = {"id": uuid4().hex[:12], "owner_id": actor.user_id, "name": EXAMPLE_NAME,
                   "description": EXAMPLE_DESCRIPTION, "project_type": "land", "country": None, "city": None,
                   "latitude": None, "longitude": None, "attachments": [EXAMPLE_MARKER],
                   "created_at": now, "updated_at": now}
        db.add("projects", **project)
        payload = GroundingArtifactRequest(**EXAMPLE_ARTIFACT)
        row = db.designs.create(project["id"], payload.name, snapshot(payload), actor.user_id,
                                {"kind": "user", "example": EXAMPLE_KEY})
        try:
            calculation = potential_calculations.create_calculation(
                db, project["id"], row["artifact_id"], row["version"], PotentialCalculationRequest().model_dump(),
                actor.user_id)
        except potential_calculations.CalculationBlocked as exc:
            raise HTTPException(exc.status, exc.detail) from exc
        status = design_status(db, project["id"])
    # Dispatch only after the transaction has committed, as the normal calculation endpoint does.
    # A failed dispatch leaves the example usable: the user can press Calcular.
    try:
        tasks.calculate_artifact_potential.apply_async(args=[calculation["id"]], task_id=calculation["id"])
    except Exception:
        potential_calculations.mark_dispatch_failed(store, calculation["id"])
    return {"created": True, "project": {**project, "design_status": status}}
