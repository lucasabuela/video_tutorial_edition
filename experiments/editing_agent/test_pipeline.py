"""Offline regression tests for worker-facing pipeline contracts."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.services.job_service import ToolCall
from backend.worker.pilot import progress

sys.path.insert(0, str(Path(__file__).parent))
from plan import validate_plan
from sandbox import Sandbox, daemon_path
from trial import ARISTOTE_MODEL, ToolTrace, add_usage, make_client, save_usage
from voice import Listener, audio_window


def valid_plan():
    return {
        "title": "Test",
        "steps": [
            {
                "start": 0,
                "end": 2,
                "title": "Action",
                "narration": "Cliquer",
                "spoken": "Cliquer",
                "zoom": "",
            }
        ],
        "cuts": [],
    }


def test_external_plan_validation():
    assert validate_plan(valid_plan(), 2, []) == []
    for value in (
        None,
        {},
        {"title": "Test", "steps": None},
        {"title": "Test", "steps": [None], "cuts": []},
    ):
        assert validate_plan(value, 2, [])
    for value in (True, float("nan"), float("inf"), -1):
        plan = valid_plan()
        plan["steps"][0]["start"] = value
        assert validate_plan(plan, 2, [])


def test_provider_selection():
    with (
        patch("trial.dotenv_values", return_value={}),
        patch.dict("os.environ", {"ARISTOTE_API_KEY": "secret"}, clear=True),
        patch("trial.OpenAI") as client,
    ):
        make_client(ARISTOTE_MODEL)
        assert (
            client.call_args.kwargs["base_url"] == "https://llm.aristote.education/v1"
        )
    with (
        patch("trial.dotenv_values", return_value={}),
        patch.dict("os.environ", {"OPENAI_API_KEY": "secret"}, clear=True),
        patch("trial.OpenAI"),
        patch("trial.ResponsesClient") as responses,
    ):
        make_client("gpt-6.1-terra")
        responses.assert_called_once()


@pytest.mark.parametrize("base_url", ["", "https://api.openai.com/v1/"])
def test_terra_uses_responses_with_default_or_explicit_openai_url(base_url):
    with (
        patch("trial.dotenv_values", return_value={}),
        patch.dict(
            "os.environ", {"OPENAI_API_KEY": "placeholder", "OPENAI_BASE_URL": base_url}
        ),
    ):
        client = make_client("gpt-6.1-terra")
        assert str(client.client.base_url) == "https://api.openai.com/v1/"


def test_usage_artifact(tmp_path):
    tokens = {"input": 0, "cached": 0, "output": 0}
    add_usage(
        tokens,
        SimpleNamespace(
            usage=SimpleNamespace(
                prompt_tokens=10,
                completion_tokens=5,
                prompt_tokens_details=SimpleNamespace(cached_tokens=2),
            )
        ),
    )
    save_usage(tmp_path, "plan", "unknown", tokens, 1)
    assert json.loads((tmp_path / "plan-result.json").read_text())["tokens"] == {
        "input": 10,
        "cached": 2,
        "output": 5,
    }


def test_sandbox_network_label_and_truncation(tmp_path):
    sandbox = Sandbox(tmp_path / "base.mp4")
    with (
        patch.dict("os.environ", {"TUTOGEN_SANDBOX_LABEL": "job-1"}),
        patch("sandbox.subprocess.run") as run,
    ):
        sandbox.__enter__()
        command = run.call_args.args[0]
        assert command[command.index("--network") + 1] == "none"
        assert "tutogen.job=job-1" in command
    with (
        patch(
            "sandbox.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout=b"12345"),
        ),
        pytest.raises(ValueError, match="read limit"),
    ):
        sandbox.read("file", limit=4)


def test_restore_rejects_symlink(tmp_path):
    (tmp_path / "escape").symlink_to("/etc/passwd")
    with pytest.raises(ValueError, match="symbolic"):
        Sandbox(tmp_path / "base.mp4").restore_project(tmp_path)


def test_compose_bind_uses_daemon_path(monkeypatch):
    monkeypatch.setenv("TUTOGEN_DOCKER_DATA_ROOT", "/host/repo/data")
    assert daemon_path(Path("/app/data/artifacts/base.mp4")) == Path(
        "/host/repo/data/artifacts/base.mp4"
    )
    with pytest.raises(ValueError):
        daemon_path(Path("/app/backend/.env"))


def test_tool_trace_redacts_result_and_reports_nonzero_shell_exit(capsys):
    call = ToolTrace("edit", "2-1", "bash")
    call.finish("exit code 127\nprivate command output")
    output = capsys.readouterr().out
    assert "private command output" not in output
    started, finished = [progress(line, 0) for line in output.splitlines()]
    assert started == (
        "overlays",
        "tool:bash",
        ToolCall("overlays:2-1", "bash", "running", None),
    )
    assert finished is not None and finished[2] is not None
    assert finished[2].status == "failed"
    assert finished[2].elapsed_ms is not None


def test_terra_guards_preserve_qwen_defaults():
    from trial import check_budget, request_options

    assert request_options(ARISTOTE_MODEL) == {}
    assert request_options("gpt-6.1-terra") == {"max_completion_tokens": 16000}
    with pytest.raises(RuntimeError, match="observed token"):
        check_budget("gpt-6.1-terra", {"input": 300000, "output": 0}, [])
    with pytest.raises(RuntimeError, match="context estimate"):
        check_budget(
            "gpt-6.1-terra", {"input": 0, "output": 0}, [{"content": "x" * 350000}]
        )
    check_budget(ARISTOTE_MODEL, {"input": 999999, "output": 0}, [])


def test_offline_project_references(tmp_path):
    from trial import project_reference_errors

    index = tmp_path / "index.html"
    index.write_text('<script src="assets/gsap.min.js"></script>')
    assert project_reference_errors(tmp_path) == []
    index.write_text('<script src="https://cdn.example/a.js"></script>')
    assert project_reference_errors(tmp_path)


class FakeVoiceSandbox:
    """Answer with the next transcript, and keep the Whisper commands."""

    def __init__(self, *transcripts):
        self.files = {"voice/1.wav": b"first"}
        self.transcripts = list(transcripts)
        self.commands = []

    def read(self, path):
        return self.files[path]

    def bash(self, command):
        if command.startswith("ffprobe"):
            return 0, "5.28\n"
        self.commands.append(command)
        return 0, self.transcripts.pop(0)


@pytest.mark.parametrize(
    ("duration", "window"),
    [(1, 384), (5.28, 384), (9.84, 576), (27, 1472), (28, 0), (40, 0)],
)
def test_audio_window(duration, window):
    assert audio_window(duration) == window


def test_sound_is_transcribed_again_only_when_it_changes():
    sandbox = FakeVoiceSandbox("Cliquer", "Fermer")
    listener = Listener(sandbox)
    assert listener.hear("voice/1.wav") == "Cliquer"
    assert listener.check("voice/1.wav", valid_plan()["steps"][0]) == ("Cliquer", 1)
    assert len(sandbox.commands) == 1
    sandbox.files["voice/1.wav"] = b"second"
    assert listener.hear("voice/1.wav") == "Fermer"


def test_rejection_needs_a_full_window():
    step = valid_plan()["steps"][0]
    sandbox = FakeVoiceSandbox("Cliquer Cliquer Cliquer", "Cliquer")
    assert Listener(sandbox).check("voice/1.wav", step) == ("Cliquer", 1)
    assert ["-ac 384 " in command for command in sandbox.commands] == [True, False]
    assert "-ac 0 " in sandbox.commands[1]
    sandbox = FakeVoiceSandbox("Fermer", "Fermer")
    assert Listener(sandbox).check("voice/1.wav", step) == ("Fermer", 0)


def test_valid_plan_is_accepted_after_view_frames_spend_the_budget(tmp_path):
    """50 overview frames, then 6 x 8 viewed frames: the review no longer fits."""
    import plan

    def reply(name, arguments):
        call = SimpleNamespace(
            id=name,
            function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
        )
        message = SimpleNamespace(
            tool_calls=[call], model_dump=lambda **_: {"role": "assistant"}
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    view = reply("view_frames", {"times": [float(t) for t in range(8)]})
    submit = reply("submit", valid_plan())
    replies = iter([view] * 6 + [submit] * (plan.MAX_CALLS - 6))

    def save_usage(output, *_):
        (output / "plan-result.json").write_text("{}")

    out = tmp_path / "out"
    with (
        patch.object(sys, "argv", ["plan.py", "video.mp4", str(out)]),
        patch("plan.make_client"),
        patch("plan.call_model", side_effect=lambda *_, **__: next(replies)),
        patch("plan.add_usage"),
        patch("plan.check_budget"),
        patch("plan.save_usage", side_effect=save_usage),
        patch("plan.event"),
        patch("plan.subprocess.run", return_value=SimpleNamespace(stdout="200")),
        patch("plan.still_passages", return_value=[]),
        patch("plan.frames", return_value=[]),
        patch("plan.validate_plan", return_value=[]),
    ):
        plan.main()
    assert json.loads((out / "plan.json").read_text())["title"] == "Test"


def test_review_frames_shrink_to_the_budget_left():
    from plan import review_times

    steps = valid_plan()["steps"] * 6
    assert len(review_times(steps, 10, 100)) == 18
    assert len(review_times(steps, 10, 17)) == 12
    assert len(review_times(steps, 10, 7)) == 6
    assert len(review_times(steps, 10, 4)) == 4
    assert review_times(steps, 10, 0) == []


def test_worker_waits_longer_than_the_trial_can_run():
    """The worker must let trial.py stop itself and write its results."""
    import trial

    from backend.worker import pilot

    slow = pilot.MODEL == trial.ARISTOTE_MODEL
    limit = trial.SLOW_MAX_SECONDS if slow else trial.MAX_SECONDS
    call = trial.SLOW_CALL_SECONDS if slow else trial.CALL_SECONDS
    render = trial.RENDER_SECONDS
    # The time limit is checked before each call: one call and the final render can
    # still start just before it.
    timeout = pilot.OVERLAYS_TIMEOUT
    assert timeout > limit + call + render


@pytest.mark.parametrize("height", [696, 814])
def test_qwen_scale_follows_the_base_video(tmp_path, height):
    import subprocess

    from trial import qwen_hint

    base = tmp_path / "base.mp4"
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-f", "lavfi"),
            *("-i", f"color=size=1280x{height}:duration=0.1", str(base)),
        ],
        check=True,
    )
    assert f"y * {height / 1000}" in qwen_hint(base)
