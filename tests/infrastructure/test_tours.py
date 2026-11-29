"""Guided-tour progress is private to the signed-in user and validated."""

from tests.infrastructure.test_identity import env, headers, human  # noqa: F401


def test_tour_progress_is_stored_per_user_and_never_crosses_accounts(env):  # noqa: F811
    _, services, client, actor, _, _ = env
    _, ana, _ = human(services, actor, "ana@example.com", "designer")
    _, luis, _ = human(services, actor, "luis@example.com")

    assert client.get("/api/v1/me/tours", headers=headers(ana)).json() == {"items": []}
    first = client.put("/api/v1/me/tours/welcome", headers=headers(ana), json={"version": 1, "status": "seen", "step": 2})
    assert first.status_code == 200 and first.json()["step"] == 2 and first.json()["status"] == "seen"
    done = client.put("/api/v1/me/tours/welcome", headers=headers(ana), json={"version": 1, "status": "completed", "step": 3})
    assert done.json()["status"] == "completed"
    items = client.get("/api/v1/me/tours", headers=headers(ana)).json()["items"]
    assert [(i["tour_id"], i["version"], i["status"], i["step"]) for i in items] == [("welcome", 1, "completed", 3)]
    assert "user_id" not in items[0]

    # Another user (default role) has their own empty state and writes their own row.
    assert client.get("/api/v1/me/tours", headers=headers(luis)).json() == {"items": []}
    assert client.put("/api/v1/me/tours/welcome", headers=headers(luis),
                      json={"version": 1, "status": "dismissed", "step": 0}).status_code == 200
    assert client.get("/api/v1/me/tours", headers=headers(ana)).json()["items"][0]["status"] == "completed"


def test_a_new_version_replaces_the_row_and_an_older_one_is_rejected(env):  # noqa: F811
    _, services, client, actor, _, _ = env
    _, ana, _ = human(services, actor, "ana@example.com", "designer")
    put = lambda body: client.put("/api/v1/me/tours/welcome", headers=headers(ana), json=body)  # noqa: E731
    assert put({"version": 1, "status": "completed", "step": 3}).status_code == 200
    assert put({"version": 2, "status": "seen", "step": 0}).json()["version"] == 2
    assert put({"version": 1, "status": "dismissed", "step": 1}).status_code == 409
    assert len(client.get("/api/v1/me/tours", headers=headers(ana)).json()["items"]) == 1


def test_tour_requests_are_validated_and_need_authentication(env):  # noqa: F811
    _, services, client, actor, _, _ = env
    _, ana, _ = human(services, actor, "ana@example.com", "designer")
    ok = {"version": 1, "status": "seen", "step": 0}
    assert client.get("/api/v1/me/tours").status_code == 401
    assert client.put("/api/v1/me/tours/welcome", json=ok).status_code == 401
    for bad_id in ("Welcome", "-x", "a" * 65, "a b"):
        assert client.put(f"/api/v1/me/tours/{bad_id}", headers=headers(ana), json=ok).status_code == 422, bad_id
    for bad in ({**ok, "status": "done"}, {**ok, "version": 0}, {**ok, "step": -1}, {**ok, "user_id": "x"}, {"status": "seen"}):
        assert client.put("/api/v1/me/tours/welcome", headers=headers(ana), json=bad).status_code == 422, bad
    assert client.get("/api/v1/me/tours", headers=headers(ana)).json() == {"items": []}
