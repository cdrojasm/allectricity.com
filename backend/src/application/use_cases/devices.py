"""Administrador de dispositivos.

Funciones sobre una transaccion abierta (`db`) para que `IdentityService` registre el dispositivo en la
misma transaccion que crea la sesion, mas `DeviceService` para las rutas.

Decisiones:
- Limite (SPAT_MAX_DEVICES_PER_USER, defecto 10): al registrar un dispositivo nuevo por encima del limite se
  cierra la sesion del menos reciente (primero los no confiables); no se rechaza el inicio de sesion.
- Un dispositivo cerrado ("revoked") vuelve a ser "active" si inicia sesion de nuevo; uno "blocked" no.
- El bloqueo es por `device_id`, que elige el cliente: frena un navegador conocido, no a quien borre su
  almacenamiento. Para eso estan el cambio de contrasena y el cierre de todas las sesiones.
- TODO: correo de "nuevo dispositivo". `mail_outbox` hoy solo sirve al restablecimiento de contrasena
  (reset_id obligatorio); cuando haya una plantilla generica se envia desde `_notify_new_device`.
"""

import logging
import os
from urllib.parse import unquote

from src.application.use_cases.identity import audit, now, uid
from src.domain.devices import clean_name, default_name, new_device_id, parse_user_agent, valid_device_id
from src.domain.identity import ServiceError

logger = logging.getLogger("spat.devices")
BLOCKED_MESSAGE = "Este dispositivo está bloqueado en tu cuenta. Entra desde otro dispositivo y desbloquéalo."
NOT_FOUND = "No encontramos ese dispositivo"


def max_devices():
    try:
        return max(1, int(os.environ.get("SPAT_MAX_DEVICES_PER_USER", "10")))
    except ValueError:
        return 10


def public_device(row, current_device_row_id=None):
    out = {k: v for k, v in row.items() if k not in {"user_agent"}}
    out["is_current"] = row["id"] == current_device_row_id
    return out


def client_context(request):
    """Datos del cliente desde las cabeceras. Nunca lanza: un dato malo se ignora."""
    try:
        from src.infrastructure.security.client_ip import get_client_ip

        ip = get_client_ip(request)
    except Exception:
        ip = request.client.host if request.client else None
    return {
        "device_id": request.headers.get("x-device-id"),
        "name": unquote(request.headers.get("x-device-name") or ""),  # el cliente lo envia con encodeURIComponent
        "user_agent": (request.headers.get("user-agent") or "")[:400],
        "ip": (ip or None) and str(ip)[:64],
    }


def revoke_device_sessions(db, device_row_id):
    t = now()
    for session in db.many("auth_sessions", device_row_id=device_row_id, revoked_at=None):
        db.change("auth_sessions", session["id"], revoked_at=t)


def _notify_new_device(db, user, device):
    logger.info("device.new user=%s device=%s name=%s ip=%s", user["id"], device["id"], device["name"], device["ip_first"])
    audit(db, user["id"], "device.new", device["id"])


def _enforce_limit(db, user_id, keep_id):
    active = [d for d in db.many("user_devices", user_id=user_id, status="active") if d["id"] != keep_id]
    excess = len(active) - (max_devices() - 1)
    if excess <= 0:
        return
    for old in sorted(active, key=lambda d: (d["trusted"], d["last_seen"]))[:excess]:
        revoke_device_sessions(db, old["id"])
        db.change("user_devices", old["id"], status="revoked", revoked_at=now(), revoked_by=None)
        audit(db, user_id, "device.evicted", old["id"])


def attach(db, user, context):
    """Registra o actualiza el dispositivo de un inicio de sesion. Devuelve la fila (con `is_new`)."""
    context = context or {}
    requested = context.get("device_id")
    device_id = requested if valid_device_id(requested) else new_device_id()
    ua = context.get("user_agent") or ""
    ip = context.get("ip")
    row = db.one("user_devices", user_id=user["id"], device_id=device_id)
    t = now()
    if row is None:
        browser, platform, kind = parse_user_agent(ua)
        row = db.add(
            "user_devices", id=uid(), user_id=user["id"], device_id=device_id,
            name=clean_name(context.get("name")) or default_name(ua), user_agent=ua or None,
            browser=browser, platform=platform, kind=kind, ip_first=ip, ip_last=ip,
            first_seen=t, last_seen=t, status="active", trusted=False, revoked_at=None, revoked_by=None,
        )
        _enforce_limit(db, user["id"], row["id"])
        _notify_new_device(db, user, row)
        return {**row, "is_new": True}
    if row["status"] == "blocked":
        raise ServiceError(403, BLOCKED_MESSAGE)
    changes = dict(last_seen=t, ip_last=ip or row["ip_last"], user_agent=ua or row["user_agent"])
    if row["status"] == "revoked":
        changes.update(status="active", revoked_at=None, revoked_by=None)
    db.change("user_devices", row["id"], **changes)
    if row["status"] == "revoked":
        _enforce_limit(db, user["id"], row["id"])
    return {**row, **changes, "is_new": False}


def touch_session_device(db, session, user, context):
    """En refresh: marca actividad del dispositivo de la sesion; si es una sesion antigua, la vincula."""
    if session.get("device_row_id"):
        device = db.one("user_devices", id=session["device_row_id"])
        if device and device["status"] == "active":
            ip = (context or {}).get("ip")
            db.change("user_devices", device["id"], last_seen=now(), ip_last=ip or device["ip_last"])
        return device
    device = attach(db, user, context)
    db.change("auth_sessions", session["id"], device_row_id=device["id"])
    return device


def device_summary(device):
    return {"device_id": device["device_id"], "name": device["name"], "is_new": bool(device.get("is_new"))}


class DeviceService:
    def __init__(self, store):
        self.store = store

    def _own(self, db, user_id, row_id):
        row = db.one("user_devices", id=row_id)
        if not row or row["user_id"] != user_id:
            raise ServiceError(404, NOT_FOUND)
        return row

    def current_row_id(self, db, principal):
        session = db.one("auth_sessions", id=principal.session_id)
        return session.get("device_row_id") if session else None

    def list(self, principal, user_id=None):
        with self.store.transaction() as db:
            mine = user_id is None or user_id == principal.user_id
            owner = principal.user_id if mine else user_id
            if not mine and not db.one("users", id=owner):
                raise ServiceError(404, "User not found")
            current = self.current_row_id(db, principal) if mine else None
            rows = sorted(db.many("user_devices", user_id=owner), key=lambda d: -d["last_seen"])
            return [public_device(r, current) for r in rows]

    def update(self, principal, row_id, name=None, trusted=None):
        with self.store.transaction(write=True) as db:
            row = self._own(db, principal.user_id, row_id)
            changes = {}
            if name is not None:
                cleaned = clean_name(name)
                if not cleaned:
                    raise ServiceError(422, "Escribe un nombre para el dispositivo")
                changes["name"] = cleaned
            if trusted is not None:
                changes["trusted"] = bool(trusted)
            if changes:
                db.change("user_devices", row_id, **changes)
                if "name" in changes:
                    audit(db, principal.user_id, "device.renamed", row_id)
                if "trusted" in changes:
                    audit(db, principal.user_id, "device.trusted" if trusted else "device.untrusted", row_id)
            return public_device({**row, **changes}, self.current_row_id(db, principal))

    def revoke(self, principal, row_id, block=False, user_id=None):
        """Cierra las sesiones del dispositivo. `user_id` distinto del propio solo lo permite la ruta de admin."""
        owner = user_id or principal.user_id
        with self.store.transaction(write=True) as db:
            row = self._own(db, owner, row_id)
            revoke_device_sessions(db, row_id)
            db.change("user_devices", row_id, status="blocked" if block else "revoked",
                      revoked_at=now(), revoked_by=principal.user_id)
            action = "device.blocked" if block else "device.revoked"
            audit(db, principal.user_id, ("admin." if owner != principal.user_id else "") + action, row_id)

    def unblock(self, principal, row_id):
        with self.store.transaction(write=True) as db:
            row = self._own(db, principal.user_id, row_id)
            if row["status"] == "blocked":
                db.change("user_devices", row_id, status="revoked")
                audit(db, principal.user_id, "device.unblocked", row_id)

    def revoke_others(self, principal):
        with self.store.transaction(write=True) as db:
            current = self.current_row_id(db, principal)
            count = 0
            for row in db.many("user_devices", user_id=principal.user_id, status="active"):
                if row["id"] == current:
                    continue
                revoke_device_sessions(db, row["id"])
                db.change("user_devices", row["id"], status="revoked", revoked_at=now(), revoked_by=principal.user_id)
                count += 1
            # Sesiones sin dispositivo (antiguas) distintas de la actual tambien se cierran.
            for session in db.many("auth_sessions", user_id=principal.user_id, revoked_at=None):
                if session["id"] != principal.session_id and not session.get("device_row_id"):
                    db.change("auth_sessions", session["id"], revoked_at=now())
            audit(db, principal.user_id, "device.revoked_others", principal.session_id)
            return {"revoked": count}
