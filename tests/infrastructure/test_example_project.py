"""The example project: cloned from fixed data, calculated through the normal queue, no agent tokens."""

from src.infrastructure.entrypoint.api import example_routes
from src.infrastructure.entrypoint.worker import tasks

from tests.infrastructure.test_identity import env, headers  # noqa: F401


def test_example_is_created_with_design_and_queued_calculation(env, monkeypatch):  # noqa: F811
    _, services, client, _, tokens, _ = env
    queued = []
    monkeypatch.setattr(tasks.calculate_artifact_potential, "apply_async",
                        lambda args, task_id: queued.append((args, task_id)))
    # Any use of the agent would be a token spend: make it fail loudly.
    monkeypatch.setattr(tasks, "enqueue_agent_step", lambda *a, **k: (_ for _ in ()).throw(AssertionError("agent used")))

    response = client.post("/api/v1/examples/proyecto", headers=headers(tokens))
    assert response.status_code == 200
    body = response.json()
    project = body["project"]
    assert body["created"] is True and project["name"] == example_routes.EXAMPLE_NAME

    base = f"/api/v1/projects/{project['id']}/artefactos-diseno-tierras"
    [artifact] = client.get(base, headers=headers(tokens)).json()
    snapshot = artifact["snapshot"]
    assert snapshot["geometry"]["length_m"] == 40 and snapshot["geometry"]["width_m"] == 30
    assert snapshot["soil_layers"][0]["resistivity_ohm_m"] == 100
    assert snapshot["fault"] == {**snapshot["fault"], "current_a": 2000, "clearing_time_s": 0.5}
    assert snapshot["conductor"]["material_id"] == "copper_hard_drawn"
    calculations = client.get(f"{base}/{artifact['artifact_id']}/versions/1/calculos-potencial",
                              headers=headers(tokens)).json()
    assert [c["status"] for c in calculations] == ["pending"]
    assert queued == [([calculations[0]["id"]], calculations[0]["id"])]
    # No agent activity: no chat conversation or message was written.
    with services.store.transaction() as db:
        assert db.many("conversations", project_id=project["id"], limit=10) == []


def test_example_is_idempotent(env, monkeypatch):  # noqa: F811
    _, _, client, _, tokens, _ = env
    queued = []
    monkeypatch.setattr(tasks.calculate_artifact_potential, "apply_async",
                        lambda args, task_id: queued.append(task_id))
    first = client.post("/api/v1/examples/proyecto", headers=headers(tokens)).json()
    second = client.post("/api/v1/examples/proyecto", headers=headers(tokens)).json()
    assert first["created"] is True and second["created"] is False
    assert second["project"]["id"] == first["project"]["id"]
    assert len(queued) == 1
    projects = client.get("/api/v1/projects", headers=headers(tokens)).json()
    assert [p["name"] for p in projects].count(example_routes.EXAMPLE_NAME) == 1


def test_example_requires_authentication(env):  # noqa: F811
    _, _, client, _, _, _ = env
    assert client.post("/api/v1/examples/proyecto").status_code == 401
