import pytest

from talos.modules.response_spaces.application.triage_readiness import disposition


@pytest.mark.parametrize(
    "status",
    [
        "running",
        "starting",
        "executing",
        "stopping",
        "paused",
        "waiting_for_user_input",
        "waiting_for_confirmation",
    ],
)
def test_active_or_user_controlled_native_state_never_continues(status):
    assert disposition({"execution_status": status, "ready": True}, batch_completed=True) == "WAIT"


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"ready": True},
        {"execution_status": "unknown"},
        {"execution_status": "idle", "ready": False},
    ],
)
def test_unknown_readiness_does_not_release_fence(value):
    assert disposition(value, batch_completed=True) == "WAIT"


def test_finished_turn_is_reusable_only_with_ready_and_completed_batch():
    assert (
        disposition({"execution_status": "finished", "ready": True}, batch_completed=True)
        == "CONTINUE"
    )
    assert (
        disposition({"execution_status": "finished", "ready": True}, batch_completed=False)
        == "NEEDS_REVIEW"
    )


def test_idle_is_reusable_only_after_business_completion():
    assert (
        disposition({"execution_status": "idle", "ready": True}, batch_completed=True) == "CONTINUE"
    )
    assert (
        disposition({"execution_status": "idle", "ready": True}, batch_completed=False)
        == "NEEDS_REVIEW"
    )
