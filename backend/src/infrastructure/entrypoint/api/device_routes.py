"""Administrador de dispositivos: cada persona ve y controla los suyos; la administracion de usuarios, los de otros."""

from fastapi import APIRouter, Depends, Request, Response

from src.application.use_cases.devices import DeviceService
from src.infrastructure.entrypoint.api.identity_schemas import Input
from src.infrastructure.security.middleware import require
from pydantic import Field

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


class DeviceUpdate(Input):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    trusted: bool | None = None


def devices(request: Request):
    return DeviceService(request.app.state.services.store)


@router.get("")
def list_devices(actor=Depends(require()), svc=Depends(devices)):
    return svc.list(actor)


@router.post("/revoke-others")
def revoke_others(actor=Depends(require()), svc=Depends(devices)):
    return svc.revoke_others(actor)


@router.get("/admin/{user_id}")
def list_user_devices(user_id: str, actor=Depends(require("users:read")), svc=Depends(devices)):
    return svc.list(actor, user_id)


@router.delete("/admin/{user_id}/{device_id}", status_code=204)
def revoke_user_device(user_id: str, device_id: str, actor=Depends(require("users:write")), svc=Depends(devices)):
    svc.revoke(actor, device_id, user_id=user_id)
    return Response(status_code=204)


@router.patch("/{device_id}")
def update_device(device_id: str, data: DeviceUpdate, actor=Depends(require()), svc=Depends(devices)):
    return svc.update(actor, device_id, name=data.name, trusted=data.trusted)


@router.delete("/{device_id}", status_code=204)
def revoke_device(device_id: str, actor=Depends(require()), svc=Depends(devices)):
    svc.revoke(actor, device_id)
    return Response(status_code=204)


@router.post("/{device_id}/block", status_code=204)
def block_device(device_id: str, actor=Depends(require()), svc=Depends(devices)):
    svc.revoke(actor, device_id, block=True)
    return Response(status_code=204)


@router.post("/{device_id}/unblock", status_code=204)
def unblock_device(device_id: str, actor=Depends(require()), svc=Depends(devices)):
    svc.unblock(actor, device_id)
    return Response(status_code=204)
