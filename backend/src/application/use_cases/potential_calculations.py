"""Queue potential-engine calculations for artifact versions (API and agent)."""

from time import time
from uuid import uuid4

from src.domain.agent.patches import get_path, unconfirmed_critical
from src.domain.spat.grid_geometry import missing_for_calculation
from src.domain.spat.input_coherence import coherence_errors


class CalculationBlocked(Exception):
    """The artifact version cannot be calculated yet; `detail` says why."""

    def __init__(self, status: int, detail):
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def provisional_info(artifact: dict | None) -> dict:
    """Critical inputs the agent assumed (or defaulted) and nobody confirmed; a result built on them is provisional."""
    provenance = ((artifact or {}).get("origin") or {}).get("provenance") or {}
    assumed = unconfirmed_critical(artifact["snapshot"], provenance) if artifact and provenance else []
    return {"provisional": bool(assumed), "assumed_inputs": assumed}


def with_provisional(db, row: dict) -> dict:
    """Mark a calculation row provisional when its artifact version still rests on unconfirmed critical inputs."""
    artifact = db.designs.get_version(row["project_id"], row["artifact_id"], row["artifact_version"])
    return {**row, **provisional_info(artifact)}


def create_calculation(db, project_id: str, artifact_id: str, version: int, parameters: dict, actor_id: str) -> dict:
    """Insert a pending calculation; the caller dispatches the worker after commit."""
    artifact = db.designs.get_version(project_id, artifact_id, version)
    if not artifact:
        raise CalculationBlocked(404, "Artifact version not found")
    missing = missing_for_calculation(artifact["snapshot"])
    # A critical value that is truly absent still blocks; one that merely lacks confirmation does not.
    provenance = (artifact.get("origin") or {}).get("provenance") or {}
    missing += [path for path in unconfirmed_critical(artifact["snapshot"], provenance)
                if get_path(artifact["snapshot"], path) in (None, []) and path not in missing] if provenance else []
    if missing:
        raise CalculationBlocked(409, {"message": "El artefacto está incompleto para calcular", "missing": missing})
    # Assumed (not absent) critical inputs no longer block: the result is flagged provisional instead.
    # BL-15: deterministic coherence rules; an error means the data cannot describe a real design.
    incoherent = coherence_errors(artifact["snapshot"])
    if incoherent:
        raise CalculationBlocked(409, {"message": "Los datos de entrada no son coherentes; corrígelos antes de calcular: "
                                                  + " ".join(d["message"] for d in incoherent),
                                       "coherence": incoherent})
    now = int(time())
    row = {"id": str(uuid4()), "project_id": project_id, "artifact_id": artifact_id, "artifact_version": version,
           "status": "pending", "parameters": parameters, "result": None, "trace": None, "error": None,
           "created_by": actor_id, "created_at": now, "updated_at": now}
    db.add("calculos_potencial_tierras", **row)
    return {**row, **provisional_info(artifact)}


def mark_dispatch_failed(store, calculation_id: str) -> None:
    with store.transaction(write=True) as db:
        db.change("calculos_potencial_tierras", calculation_id, status="failed",
                  error="No se pudo encolar el cálculo", updated_at=int(time()))
