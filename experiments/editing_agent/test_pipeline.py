"""Offline regression tests for worker-facing pipeline contracts."""

import json
import shlex
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backend.services.job_service import ToolCall
from backend.worker.pilot import progress, rejected_step

sys.path.insert(0, str(Path(__file__).parent))
from plan import overview_times, validate_plan
from sandbox import Sandbox, daemon_path
from trial import ARISTOTE_MODEL, ToolTrace, add_usage, make_client, save_usage
from voice import (
    HuggingFaceTranscriber,
    LocalSandboxTranscriber,
    VoiceRejected,
    make_transcriber,
    record,
    video_size,
)

SENTENCE = "Cliquez sur le bouton Close."


def valid_plan():
    return {
        "title": "Test",
        "steps": [
            {
                "start": 0,
                "end": 2,
                "title": "Action",
                "narration": SENTENCE,
                "spoken": SENTENCE,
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


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ({"OPENAI_API_KEY": "a", "HF_TOKEN": "b"}, "openai"),
        ({"OPENAI_API_KEY": "a"}, "openai"),
        ({"HF_TOKEN": "b"}, "huggingface"),
    ],
)
def test_transcriber_prefers_openai(keys, expected):
    with (
        patch("voice.dotenv_values", return_value={}),
        patch("trial.dotenv_values", return_value={}),
        patch.dict("os.environ", keys, clear=True),
    ):
        transcriber = make_transcriber()
    assert isinstance(transcriber, HuggingFaceTranscriber) == (
        expected == "huggingface"
    )


def test_transcriber_needs_a_key():
    with (
        patch("voice.dotenv_values", return_value={}),
        patch.dict("os.environ", {}, clear=True),
        pytest.raises(SystemExit, match="OPENAI_API_KEY or HF_TOKEN"),
    ):
        make_transcriber()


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


@pytest.mark.parametrize(
    ("spoken", "accepted"),
    [("Cliquez sur « Close ».", False), ("Cliquez sur le bouton « Close ».", True)],
)
def test_short_sentence_is_refused(spoken, accepted):
    plan = valid_plan()
    plan["steps"][0]["spoken"] = spoken
    assert (validate_plan(plan, 2, []) == []) is accepted


class FakeVoice:
    """The container, the transcriber and the model, with the given transcripts."""

    def __init__(self, *transcripts, spelling="Cliquez sur le bouton Clauze."):
        self.transcripts = list(transcripts)
        self.said, self.requests, self.questions = [], [], []
        self.audio = SimpleNamespace(
            transcriptions=SimpleNamespace(create=self._transcribe)
        )
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._answer))
        self.spelling = spelling
        self.seen = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def bash(self, command):
        if command.startswith("say "):
            self.said.append(shlex.split(command)[2])
        return 0, ""

    def read(self, path):
        return b"sound"

    def _transcribe(self, **request):
        self.requests.append(request)
        return SimpleNamespace(text=self.transcripts.pop(0))

    def _answer(self, *, messages, tools, **_):  # both required by ResponsesClient
        # It only sends the messages added since its last call.
        new = messages[self.seen :]
        self.seen = len(messages)
        self.questions += [m["content"] for m in new if m["role"] == "user"]
        message = SimpleNamespace(content=self.spelling)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    def record(self, output):
        with patch("voice.Sandbox", return_value=self):
            record(valid_plan(), output, self, self, output / "v.mp4", "gpt-6.1-terra")


def test_voice_needs_no_model_when_it_is_heard_correctly(tmp_path, capsys):
    voice = FakeVoice("cliquez sur le bouton close")
    voice.record(tmp_path)
    assert voice.said == [SENTENCE]
    assert voice.questions == []
    assert (tmp_path / "1.wav").read_bytes() == b"sound"
    assert json.loads((tmp_path / "voice-verified.json").read_text())["plan"]
    # The expected text would let the transcriber guess a badly said sentence.
    assert SENTENCE not in str(voice.requests)
    events = [progress(line, 1) for line in capsys.readouterr().out.splitlines()]
    assert ("voice", "step:1/1", None) in events


def test_model_spells_a_rejected_sentence_again(tmp_path, capsys):
    voice = FakeVoice("Kykes rocruz", SENTENCE)
    voice.record(tmp_path)
    assert voice.said == [SENTENCE, voice.spelling]
    assert "Kykes rocruz" in voice.questions[0]
    tools = [
        event[2]
        for line in capsys.readouterr().out.splitlines()
        if (event := progress(line, 1)) and event[2] and event[2].status != "running"
    ]
    assert [(tool.id, tool.name, tool.status) for tool in tools] == [
        ("voice:1-1", "say", "succeeded"),
        ("voice:1-2", "listen", "rejected"),
        ("voice:1-3", "say", "succeeded"),
        ("voice:1-4", "listen", "succeeded"),
    ]


def test_voice_stops_after_two_new_spellings(tmp_path):
    voice = FakeVoice("Kruz", "Krach", "Kruz", spelling="")
    with pytest.raises(VoiceRejected, match="step 1"):
        voice.record(tmp_path)
    assert voice.said == [SENTENCE] * 3
    assert ["Krach" in question for question in voice.questions] == [False, True]
    assert not (tmp_path / "voice-verified.json").exists()


def test_worker_reads_the_rejected_step():
    line = 'TUTOGEN_EVENT {"stage": "voice", "message": "Rejected step %s"}'
    assert rejected_step(line % 6, 7) == "voice_step_6_rejected"
    assert rejected_step(line % 8, 7) is None
    assert rejected_step(line % "6; secret", 7) is None
    assert rejected_step("Rejected step 6", 7) is None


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


@pytest.mark.parametrize("model", ["gpt-6.1-terra", ARISTOTE_MODEL])
def test_worker_waits_longer_than_the_trial_can_run(model):
    """The worker must let trial.py stop itself and write its results."""
    import trial

    from backend.worker import pilot

    slow = model == trial.ARISTOTE_MODEL
    limit = trial.SLOW_MAX_SECONDS if slow else trial.MAX_SECONDS
    call = trial.SLOW_CALL_SECONDS if slow else trial.CALL_SECONDS
    render = trial.RENDER_SECONDS
    # The time limit is checked before each call: one call and the final render can
    # still start just before it.
    timeout = pilot.OVERLAYS_TIMEOUTS[model]
    assert timeout > limit + call + render


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ({"OPENAI_API_KEY": "a", "ARISTOTE_API_KEY": "b"}, "gpt-6.1-terra"),
        ({"ARISTOTE_API_KEY": "b"}, ARISTOTE_MODEL),
        ({}, ARISTOTE_MODEL),
    ],
)
def test_pilot_prefers_openai(keys, expected):
    from backend.worker import pilot

    with (
        patch("backend.worker.pilot.dotenv_values", return_value={}),
        patch.dict("os.environ", keys, clear=True),
    ):
        assert pilot.pilot_model() == expected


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


@pytest.mark.parametrize("duration", [20.0, 54.07, 150.0, 299.0])
def test_overview_covers_the_whole_recording(duration):
    times = overview_times(duration, 50)
    assert len(times) <= 50 and times[0] == 0
    # Not in the last second, where the picture may already have ended.
    assert 1 <= duration - times[-1] <= max(3, duration / 50) + 1
    assert all(b - a >= 3 for a, b in pairwise(times))


def test_video_size_is_measured(tmp_path):
    video = tmp_path / "odd.mp4"
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-f", "lavfi", "-i"),
            *("color=size=1919x1081:duration=0.2", "-c:v", "libx264"),
            *("-pix_fmt", "yuv444p", str(video)),
        ],
        check=True,
    )
    assert video_size(video) == (1919, 1081)


def test_model_stages_get_the_model_time_limit():
    """Every stage given the model must get that model's time limit, not the default.

    Aristote is slower than OpenAI: the default limit made its stages time out.
    """
    import ast
    import inspect

    from backend.worker import pilot

    tree = ast.parse(inspect.getsource(pilot.execute))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "script"
        and any(isinstance(arg, ast.Starred) for arg in node.args)
    ]
    assert calls, "no stage is given the model"
    for call in calls:
        keywords = {keyword.arg for keyword in call.keywords}
        assert "time_limit" in keywords, f"stage at line {call.lineno} has no limit"


def test_huggingface_retries_a_transient_error(tmp_path, capsys):
    """A 503 while Whisper loads must not fail the job; the last failure is reported."""
    import io
    import urllib.error

    from voice import HuggingFaceTranscriber

    sound = tmp_path / "1.wav"
    sound.write_bytes(b"RIFF")
    busy = urllib.error.HTTPError("url", 503, "loading", {}, None)
    answer = io.BytesIO(b'{"text": "Cliquez"}')
    transcriber = HuggingFaceTranscriber("token")
    with (
        patch("voice.urllib.request.urlopen", side_effect=[busy, answer]),
        patch("voice.time.sleep"),
    ):
        heard = transcriber.create(model="m", file=sound, language="fr", timeout=60)
    assert heard.text == "Cliquez"

    with (
        patch("voice.urllib.request.urlopen", side_effect=busy),
        patch("voice.time.sleep"),
        pytest.raises(urllib.error.HTTPError),
    ):
        transcriber.create(model="m", file=sound, language="fr", timeout=60)
    assert '"status": 503' in capsys.readouterr().out


def test_pilot_model_respects_explicit_env():
    from backend.worker import pilot

    with (
        patch("backend.worker.pilot.dotenv_values", return_value={}),
        patch.dict(
            "os.environ",
            {"OPENAI_API_KEY": "a", "TUTOGEN_PILOT_MODEL": "gemini-2.5-flash"},
            clear=True,
        ),
    ):
        assert pilot.pilot_model() == "gemini-2.5-flash"


@pytest.mark.parametrize(
    "keys",
    [
        {},
        {
            "OPENAI_API_KEY": "gemini-key",
            "OPENAI_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai/",
        },
    ],
)
def test_transcriber_falls_back_to_local_sandbox_without_openai_or_hf(keys):
    sandbox = Sandbox(Path("base.mp4"))
    with (
        patch("voice.dotenv_values", return_value={}),
        patch.dict("os.environ", keys, clear=True),
    ):
        transcriber = make_transcriber(sandbox)
    assert isinstance(transcriber, LocalSandboxTranscriber)
    assert transcriber.sandbox is sandbox


def test_local_sandbox_transcriber_runs_listen(tmp_path):
    sandbox = SimpleNamespace(bash=lambda cmd, timeout=60: (0, "Cliquez ici\n"))
    transcriber = LocalSandboxTranscriber(sandbox)  # type: ignore[arg-type]
    heard = transcriber.create(
        model="gpt-4o-transcribe",
        file=tmp_path / "1.wav",
        language="fr",
        timeout=60,
    )
    assert heard.text == "Cliquez ici"
