import json

import pytest

from app.core.contracts import CreateRunRequest
from app.core.errors import ModuleNotImplemented
from app.modules.fleet.simulator import create_run


def test_fixture_is_seeded_and_has_nine_joints():
    first = create_run(CreateRunRequest(seed=7))
    second = create_run(CreateRunRequest(seed=7))
    assert len(first.observations["fleet"]["joints"]) == 9
    assert (
        first.observations["windows"]["R1/J1"]["temperature_c"]
        == second.observations["windows"]["R1/J1"]["temperature_c"]
    )
    assert first.summary.fixture_only
    assert not first.ground_truth["eligible_for_benchmark"]


def test_no_answer_fields_in_observations():
    observations = json.dumps(create_run(CreateRunRequest()).observations)
    for field in ('"scenario"', '"ground_truth"', '"fault_location"', '"diagnosis"'):
        assert field not in observations


def test_unimplemented_faults_do_not_look_healthy():
    with pytest.raises(ModuleNotImplemented):
        create_run(CreateRunRequest(scenario="bearing_wear"))
