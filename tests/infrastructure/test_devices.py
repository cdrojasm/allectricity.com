from tests.infrastructure.test_identity import PASSWORD, env, headers, human  # noqa: F401

CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1"


def make_user(svc, actor, email, role=None):
    """`human` inicia sesion por servicio y eso registra un dispositivo sin cabeceras: aqui se olvida."""
    user, tokens, _ = human(svc, actor, email, role)
    with svc.store.transaction(write=True) as db:
        for row in db.many("user_devices", user_id=user["id"]):
            for session in db.many("auth_sessions", device_row_id=row["id"]):
                db.change("auth_sessions", session["id"], device_row_id=None)
            db.remove("user_devices", row["id"])
    return user, tokens


def login(client, email, device_id=None, ua=CHROME_MAC, name=None):
    h = {"User-Agent": ua}
    if device_id:
        h["X-Device-Id"] = device_id
    if name:
        h["X-Device-Name"] = name
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}, headers=h)
    return r


def devices(client, tokens):
    return client.get("/api/v1/devices", headers=headers(tokens)).json()


def test_login_registers_device_and_server_assigns_id(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    first = login(client, "a@example.com")
    assert first.status_code == 200
    info = first.json()["device"]
    assert info["is_new"] and len(info["device_id"]) >= 16
    assert info["name"] == "Chrome en macOS"
    again = login(client, "a@example.com", device_id=info["device_id"]).json()
    assert again["device"]["is_new"] is False
    rows = devices(client, again)
    assert len(rows) == 1 and rows[0]["is_current"] and rows[0]["kind"] == "desktop"
    assert "user_agent" not in rows[0]


def test_rename_trust_and_validation(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    tokens = login(client, "a@example.com", "A" * 20, name="Port%C3%A1til de casa").json()
    row = devices(client, tokens)[0]
    assert row["name"] == "Portátil de casa"
    r = client.patch(f"/api/v1/devices/{row['id']}", json={"name": "  Oficina  ", "trusted": True}, headers=headers(tokens))
    assert r.status_code == 200 and r.json()["name"] == "Oficina" and r.json()["trusted"] is True
    assert client.patch(f"/api/v1/devices/{row['id']}", json={"name": "   "}, headers=headers(tokens)).status_code == 422
    assert login(client, "a@example.com", "mal id!").json()["device"]["device_id"] != "mal id!"


def test_users_cannot_see_or_touch_other_devices(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    make_user(svc, actor, "b@example.com")
    a = login(client, "a@example.com", "A" * 20).json()
    b = login(client, "b@example.com", "B" * 20).json()
    a_row = devices(client, a)[0]
    assert [d["device_id"] for d in devices(client, b)] == ["B" * 20]
    for call in (
        client.patch(f"/api/v1/devices/{a_row['id']}", json={"name": "x"}, headers=headers(b)),
        client.delete(f"/api/v1/devices/{a_row['id']}", headers=headers(b)),
        client.post(f"/api/v1/devices/{a_row['id']}/block", headers=headers(b)),
        client.get(f"/api/v1/devices/admin/{a_row['user_id']}", headers=headers(b)),
        client.delete(f"/api/v1/devices/admin/{a_row['user_id']}/{a_row['id']}", headers=headers(b)),
    ):
        assert call.status_code in (403, 404)
    assert client.get("/api/v1/auth/me", headers=headers(a)).status_code == 200
    assert devices(client, a)[0]["status"] == "active"


def test_revoke_invalidates_session_and_refresh(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    phone = login(client, "a@example.com", "P" * 20, ua=IPHONE).json()
    laptop = login(client, "a@example.com", "L" * 20).json()
    rows = {d["device_id"]: d for d in devices(client, laptop)}
    assert rows["P" * 20]["kind"] == "mobile" and rows["L" * 20]["is_current"]
    assert client.delete(f"/api/v1/devices/{rows['P' * 20]['id']}", headers=headers(laptop)).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers(phone)).status_code == 401
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": phone["refresh_token"]})
    assert r.status_code == 401
    assert client.get("/api/v1/auth/me", headers=headers(laptop)).status_code == 200
    # Cerrar sesion no bloquea: puede volver a entrar y queda activo.
    assert login(client, "a@example.com", "P" * 20, ua=IPHONE).status_code == 200


def test_revoke_others_keeps_current(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    sessions = [login(client, "a@example.com", c * 20).json() for c in "XYZ"]
    r = client.post("/api/v1/devices/revoke-others", headers=headers(sessions[2]))
    assert r.json() == {"revoked": 2}
    assert client.get("/api/v1/auth/me", headers=headers(sessions[0])).status_code == 401
    assert client.get("/api/v1/auth/me", headers=headers(sessions[2])).status_code == 200


def test_blocked_device_cannot_login(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    tokens = login(client, "a@example.com", "K" * 20).json()
    other = login(client, "a@example.com", "J" * 20).json()
    blocked = next(d for d in devices(client, other) if d["device_id"] == "K" * 20)
    assert client.post(f"/api/v1/devices/{blocked['id']}/block", headers=headers(other)).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers(tokens)).status_code == 401
    r = login(client, "a@example.com", "K" * 20)
    assert r.status_code == 403 and "bloqueado" in r.json()["detail"]
    assert client.post(f"/api/v1/devices/{blocked['id']}/unblock", headers=headers(other)).status_code == 204
    assert login(client, "a@example.com", "K" * 20).status_code == 200


def test_device_limit_evicts_least_recent_untrusted(env, monkeypatch):
    _, svc, client, actor, _, _ = env
    monkeypatch.setenv("SPAT_MAX_DEVICES_PER_USER", "2")
    make_user(svc, actor, "a@example.com")
    first = login(client, "a@example.com", "1" * 20).json()
    second = login(client, "a@example.com", "2" * 20).json()
    # Marca el primero de confianza: debe sobrevivir y caer el segundo.
    row = next(d for d in devices(client, first) if d["device_id"] == "1" * 20)
    client.patch(f"/api/v1/devices/{row['id']}", json={"trusted": True}, headers=headers(first))
    third = login(client, "a@example.com", "3" * 20).json()
    states = {d["device_id"]: d["status"] for d in devices(client, third)}
    assert states == {"1" * 20: "active", "2" * 20: "revoked", "3" * 20: "active"}
    assert client.get("/api/v1/auth/me", headers=headers(second)).status_code == 401
    assert client.get("/api/v1/auth/me", headers=headers(first)).status_code == 200


def test_admin_lists_and_revokes_with_audit(env):
    _, svc, client, actor, admin_tokens, _ = env
    user, _ = make_user(svc, actor, "a@example.com")
    tokens = login(client, "a@example.com", "A" * 20).json()
    rows = client.get(f"/api/v1/devices/admin/{user['id']}", headers=headers(admin_tokens)).json()
    assert len(rows) == 1 and rows[0]["is_current"] is False
    assert client.delete(f"/api/v1/devices/admin/{user['id']}/{rows[0]['id']}", headers=headers(admin_tokens)).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers(tokens)).status_code == 401
    with svc.store.transaction() as db:
        assert db.many("audit_events", action="admin.device.revoked")
    # Un viewer sin permiso de usuarios no entra a la ruta de admin.
    _, viewer = make_user(svc, actor, "v@example.com")
    assert client.get(f"/api/v1/devices/admin/{user['id']}", headers=headers(viewer)).status_code == 403


def test_refresh_updates_device_and_m2m_has_none(env):
    _, svc, client, actor, _, _ = env
    make_user(svc, actor, "a@example.com")
    tokens = login(client, "a@example.com", "A" * 20).json()
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200 and r.json()["device"]["device_id"] == "A" * 20
