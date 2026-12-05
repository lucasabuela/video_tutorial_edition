"""Tests of the agent loop with a fake model client: no GPU, no network."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent.contract import AgentError, AgentInputs, AgentResult, Limits, Segment
from agent.runtime import propose_scenario

# Draft scenario format, to be replaced by the backend's
# (see docs/decisions/0008-minimal-agent.md).
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "draft_scenario_schema.json").read_text()
)

INPUTS = AgentInputs(
    duration=60.0,
    segments=[Segment(0.0, 10.0, "Bonjour"), Segment(12.0, 30.0, "On ouvre le menu")],
    screen_changes=[11.0, 25.0],
    context="Tutorial for students",
)


def scenario(frames: list[float]) -> dict[str, Any]:
    step = {
        "start": 0.0,
        "end": 30.0,
        "title": "Ouvrir le menu",
        "text": "…",
        "evidence": {"segments": [0, 1], "frames": frames},
    }
    return {"title": "Tutoriel", "steps": [step], "speedups": []}


def validate(candidate: dict[str, Any]) -> list[str]:
    """Stands in for the worker's check of the schema."""
    return [
        f"missing field `{key}`" for key in SCHEMA["required"] if key not in candidate
    ]


def tool_call(
    name: str, arguments: dict[str, Any], call_id: str = "call-1"
) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(arguments))
    )


class FakeClient:
    """Returns scripted replies, one per model call, and records the messages."""

    def __init__(self, *replies: list[SimpleNamespace] | str) -> None:
        self.replies = list(replies)
        self.received: list[list[dict[str, Any]]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        timeout: float,
    ) -> SimpleNamespace:
        self.received.append(list(messages))
        reply = self.replies.pop(0)
        message = SimpleNamespace(
            content=reply if isinstance(reply, str) else None,
            tool_calls=None if isinstance(reply, str) else reply,
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeFrames:
    def __init__(self) -> None:
        self.requested: list[float] = []

    def get_frame(self, time: float) -> bytes:
        self.requested.append(time)
        return b"jpeg"


def run(
    client: FakeClient,
    inputs: AgentInputs = INPUTS,
    frames: FakeFrames | None = None,
    limits: Limits = Limits(),  # noqa: B008 (a frozen dataclass: sharing it is harmless)
) -> AgentResult:
    return propose_scenario(
        inputs, frames or FakeFrames(), SCHEMA, validate, client, limits=limits
    )


def test_a_valid_scenario_ends_the_job() -> None:
    frames = FakeFrames()
    client = FakeClient(
        [tool_call("get_frame", {"time": 20.0})],
        [tool_call("submit_scenario", scenario([20.0]))],
    )
    result = run(client, frames=frames)
    assert result.scenario == scenario([20.0])
    assert frames.requested == [20.0]
    image_message = result.messages[3]
    assert image_message["role"] == "tool"
    assert image_message["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,"
    )


def test_a_frame_not_requested_is_rejected_and_the_model_can_fix_it() -> None:
    client = FakeClient(
        [tool_call("submit_scenario", scenario([20.0]))],
        [tool_call("get_frame", {"time": 20.0})],
        [tool_call("submit_scenario", scenario([20.0]))],
    )
    result = run(client)
    rejection = client.received[1][-1]["content"]
    assert "was not received before this submission" in rejection
    assert result.scenario == scenario([20.0])


def test_a_frame_requested_in_the_same_reply_as_the_submission_is_rejected() -> None:
    client = FakeClient(
        [
            tool_call("get_frame", {"time": 20.0}, "call-1"),
            tool_call("submit_scenario", scenario([20.0]), "call-2"),
        ],
        [tool_call("submit_scenario", scenario([20.0]))],
    )
    result = run(client)
    rejection = client.received[1][-1]["content"]
    assert "frame 20.0 s was not received before this submission" in rejection
    assert result.scenario == scenario([20.0])


def test_evidence_outside_the_step_is_rejected() -> None:
    bad = scenario([])
    bad["steps"][0]["end"] = 11.0  # segment 1 starts at 12.0
    client = FakeClient(
        [tool_call("submit_scenario", bad)],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client)
    assert "segment 1 is outside the step" in client.received[1][-1]["content"]


def test_nan_and_infinity_are_rejected_without_failing_the_job() -> None:
    bad = scenario([])
    bad["speedups"] = [
        {"start": 12.0, "end": 20.0, "factor": float("nan")}
    ]  # json.dumps writes NaN
    client = FakeClient(
        [tool_call("submit_scenario", bad)],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client)
    assert "NaN is not allowed" in client.received[1][-1]["content"]


def test_malformed_evidence_is_rejected_without_failing_the_job() -> None:
    bad = scenario([])
    bad["steps"][0]["evidence"]["frames"] = ["20"]
    bad["steps"][0]["evidence"]["segments"] = [0.5, True]
    client = FakeClient(
        [tool_call("submit_scenario", bad)],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client)
    rejection = client.received[1][-1]["content"]
    assert "segment number 0.5 is not an integer" in rejection
    assert "segment number True is not an integer" in rejection
    assert "frame time '20' is not a number" in rejection


def test_evidence_that_is_not_a_list_is_rejected_without_failing_the_job() -> None:
    bad = scenario([])
    bad["steps"][0]["evidence"]["segments"] = 1
    client = FakeClient(
        [tool_call("submit_scenario", bad)],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client)
    assert "must be lists" in client.received[1][-1]["content"]


def test_the_worker_validation_is_applied() -> None:
    client = FakeClient(
        [tool_call("submit_scenario", {"title": "Tutoriel"})],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client)
    assert "missing field `steps`" in client.received[1][-1]["content"]


def test_a_frame_outside_the_recording_is_refused() -> None:
    frames = FakeFrames()
    client = FakeClient(
        [tool_call("get_frame", {"time": 99.0})],
        [tool_call("submit_scenario", scenario([]))],
    )
    run(client, frames=frames)
    assert frames.requested == []
    assert client.received[1][-1]["content"].startswith("Error")


def test_frames_past_the_limit_are_refused_and_the_model_can_still_submit() -> None:
    frames = FakeFrames()
    client = FakeClient(
        [
            tool_call("get_frame", {"time": number / 10}, f"call-{number}")
            for number in range(61)
        ],
        [tool_call("submit_scenario", scenario([]))],
    )
    result = run(client, frames=frames)
    assert len(frames.requested) == 60
    assert client.received[1][-1]["content"].startswith(
        "Error: limit of 60 frames reached"
    )
    assert result.scenario == scenario([])


def test_the_first_message_states_the_frame_limit() -> None:
    client = FakeClient([tool_call("submit_scenario", scenario([]))])
    run(client, limits=Limits(max_frames=5))
    assert (
        "You can request at most 5 frames with `get_frame`."
        in client.received[0][1]["content"]
    )


def test_a_reply_without_tool_call_is_answered_with_a_reminder() -> None:
    client = FakeClient("Let me think.", [tool_call("submit_scenario", scenario([]))])
    run(client)
    assert client.received[1][-1] == {
        "role": "user",
        "content": "Call `get_frame` or `submit_scenario`.",
    }


def test_reaching_the_limit_fails_with_the_history() -> None:
    client = FakeClient(*[[tool_call("get_frame", {"time": 1.0})]] * 2)
    with pytest.raises(AgentError) as error:
        run(client, limits=Limits(max_model_calls=2))
    assert "Limit reached" in str(error.value)
    assert (
        len(error.value.messages) == 6
    )  # system, user, then two (assistant, tool) pairs


def test_an_empty_frame_fails_the_job() -> None:
    class EmptyFrames(FakeFrames):
        def get_frame(self, time: float) -> bytes:
            return b""

    client = FakeClient([tool_call("get_frame", {"time": 1.0})])
    with pytest.raises(AgentError) as error:
        run(client, frames=EmptyFrames())
    assert "returned no bytes" in str(error.value)


def test_a_worker_failure_fails_with_the_history() -> None:
    class BrokenFrames(FakeFrames):
        def get_frame(self, time: float) -> bytes:
            raise OSError("video missing")

    client = FakeClient([tool_call("get_frame", {"time": 1.0})])
    with pytest.raises(AgentError) as error:
        run(client, frames=BrokenFrames())
    assert "video missing" in str(error.value)
    assert error.value.messages[-1]["role"] == "assistant"


def test_untrusted_content_is_delimited() -> None:
    client = FakeClient([tool_call("submit_scenario", scenario([]))])
    run(client)
    first = client.received[0][1]["content"]
    assert "<context>\nTutorial for students\n</context>" in first
    assert "[1] 12.0-30.0: On ouvre le menu" in first
    assert "Write the scenario." in first


def test_the_duration_shown_is_rounded_down() -> None:
    client = FakeClient([tool_call("submit_scenario", scenario([]))])
    run(client, inputs=AgentInputs(**{**INPUTS.__dict__, "duration": 224.676281}))
    assert "Recording duration: 224.6 s." in client.received[0][1]["content"]


def test_a_revision_receives_the_previous_version_and_the_comment() -> None:
    revision = AgentInputs(
        **{**INPUTS.__dict__, "previous": scenario([]), "comment": "Shorter title"}
    )
    client = FakeClient([tool_call("submit_scenario", scenario([]))])
    run(client, inputs=revision)
    first = client.received[0][1]["content"]
    assert "<previous_scenario>" in first
    assert "<user_comment>\nShorter title\n</user_comment>" in first
    assert "Frames cited by the previous scenario count as received" in first


def test_a_revision_can_keep_the_frames_of_the_previous_version() -> None:
    revision = AgentInputs(
        **{**INPUTS.__dict__, "previous": scenario([20.0]), "comment": "Shorter title"}
    )
    frames = FakeFrames()
    client = FakeClient([tool_call("submit_scenario", scenario([20.0]))])
    result = run(client, inputs=revision, frames=frames)
    assert result.scenario == scenario([20.0])
    assert frames.requested == []
