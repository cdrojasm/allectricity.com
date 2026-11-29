import pytest

from src.application.use_cases import potential_calculations as pc

SNAPSHOT = {"geometry": {"length_m": 10}, "soil_layers": [{"resistivity_ohm_m": 100}],
            "fault": {"current_a": 1000, "clearing_time_s": 0.5, "surface_resistivity_ohm_m": 3000, "surface_thickness_m": 0.1}}


class FakeDB:
    def __init__(self, artifact):
        self.designs = type("D", (), {"get_version": lambda _s, *a: artifact})()
        self.rows = []

    def add(self, table, **row):
        self.rows.append(row)


def artifact(snapshot, provenance):
    return {"snapshot": snapshot, "origin": {"provenance": provenance}}


USER = {"kind": "user"}
FULL = {"soil_layers": USER, "fault.current_a": USER, "fault.clearing_time_s": USER}


def test_assumed_surface_layer_is_provisional_not_blocking():
    art = artifact(SNAPSHOT, {**FULL, "fault.surface_resistivity_ohm_m": {"kind": "assumption"},
                              "fault.surface_thickness_m": {"kind": "schema_default"}})
    row = pc.create_calculation(FakeDB(art), "p", "a", 1, {}, "u")
    assert row["provisional"] is True
    assert row["assumed_inputs"] == ["fault.surface_resistivity_ohm_m", "fault.surface_thickness_m"]


def test_confirmed_inputs_are_not_provisional():
    art = artifact(SNAPSHOT, {**FULL, "fault.surface_resistivity_ohm_m": USER, "fault.surface_thickness_m": USER})
    assert pc.create_calculation(FakeDB(art), "p", "a", 1, {}, "u")["provisional"] is False


def test_absent_surface_layer_still_blocks():
    snapshot = {**SNAPSHOT, "fault": {"current_a": 1000, "clearing_time_s": 0.5}}
    with pytest.raises(pc.CalculationBlocked) as err:
        pc.create_calculation(FakeDB(artifact(snapshot, FULL)), "p", "a", 1, {}, "u")
    assert err.value.detail["missing"] == ["fault.surface_resistivity_ohm_m", "fault.surface_thickness_m"]
