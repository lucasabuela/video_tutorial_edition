"""Offline regression tests for worker-facing pipeline contracts."""

import json
import os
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
import bookends
from plan import overview_times
from sandbox import Sandbox, daemon_path
from trial import ARISTOTE_MODEL, ToolTrace, add_usage, make_client, save_usage
from voice import HERE, VoiceRejected, record, title_sizes, video_size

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


def test_scripts_import_the_backend_when_run_as_the_worker_does(tmp_path):
    """The worker runs `python <script>`: the script's folder is on sys.path, not
    the repository root, and the project is not installed."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    for script in ("plan.py", "voice.py"):
        result = subprocess.run(
            [sys.executable, "-u", str(HERE / script), "--help"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr


def test_plan_tool_is_the_backend_format():
    from plan import TOOLS

    from backend.plan.format import tool_parameters

    assert TOOLS[1]["function"]["parameters"] == tool_parameters()


def test_voice_reports_an_invalid_plan_to_the_worker(tmp_path, capsys):
    import voice

    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"title": "Test", "steps": [], "cuts": []}))
    with (
        patch.object(sys, "argv", ["voice.py", "v.mp4", str(plan), str(tmp_path)]),
        patch("voice.media_duration", return_value=2),
        patch("plan.still_passages", return_value=[]),
        pytest.raises(SystemExit, match="there is no step"),
    ):
        voice.main()
    line = next(
        line for line in capsys.readouterr().out.splitlines() if "Invalid" in line
    )
    assert rejected_step(line, 0) == "invalid_scenario"


def test_voice_uses_the_still_passages_it_is_given(tmp_path, capsys):
    """The worker passes those of the plan job: no ffmpeg pass over the video."""
    import voice

    plan = tmp_path / "plan.json"
    step = {"title": "A", "narration": SENTENCE, "spoken": SENTENCE, "zoom": ""}
    plan.write_text(
        json.dumps(
            {"title": "T", "steps": [{"start": 0, "end": 10, **step}], "cuts": []}
        )
    )
    still = tmp_path / "still.json"
    still.write_text("[[1, 9]]")
    argv = ["voice.py", "v.mp4", str(plan), str(tmp_path), "--still", str(still)]
    with (
        patch.object(sys, "argv", argv),
        patch("voice.media_duration", return_value=10),
        patch("plan.still_passages", side_effect=AssertionError("ffmpeg pass")),
        pytest.raises(SystemExit, match="still, for about 2 s of speech"),
    ):
        voice.main()
    still.write_text("[[1]]")
    with (
        patch.object(sys, "argv", argv),
        pytest.raises(SystemExit, match="Invalid still passages"),
    ):
        voice.main()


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


def test_terra_guards_preserve_qwen_defaults(capsys):
    from trial import check_budget, request_options

    from backend.worker.pilot import model_error

    assert request_options(ARISTOTE_MODEL) == {}
    assert request_options("gpt-6.1-terra") == {"max_completion_tokens": 16000}
    # A $0.18 plan, stopped at its 5th call by the former 300 000 limit.
    check_budget("gpt-6.1-terra", {"input": 367136, "output": 1611}, [])
    with pytest.raises(RuntimeError, match="observed token"):
        check_budget("gpt-6.1-terra", {"input": 2000000, "output": 0}, [])
    # The user is told why, instead of a generic failure.
    line = capsys.readouterr().out.strip()
    assert model_error(line) == "model_budget_exceeded"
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

    def bash(self, command, timeout=240):
        if command.startswith("say "):
            self.said += shlex.split(command)[2::2]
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

    def record(self, output, plan=None):
        with patch("voice.Sandbox", return_value=self):
            record(
                plan or valid_plan(),
                output,
                self,
                self,
                output / "v.mp4",
                "gpt-6.1-terra",
            )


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
        ("voice:all-1", "say", "succeeded"),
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
        patch("plan.plan_errors", return_value=[]),
    ):
        plan.main()
    assert json.loads((out / "plan.json").read_text())["title"] == "Test"
    # The worker keeps them on the plan job, for the API's checks.
    assert json.loads((out / "still.json").read_text()) == []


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


INTRO = "Dans ce tutoriel, vous allez installer 7-Zip."
OUTRO = "Vous savez maintenant installer 7-Zip."


def plan_with_cards():
    plan = valid_plan()
    plan["intro"] = {"narration": INTRO, "spoken": INTRO}
    plan["outro"] = {"narration": OUTRO, "spoken": OUTRO}
    return plan


def test_voice_says_the_intro_and_the_conclusion(tmp_path, capsys):
    voice = FakeVoice(SENTENCE, INTRO, OUTRO)
    voice.record(tmp_path, plan_with_cards())
    assert voice.said == [SENTENCE, INTRO, OUTRO]
    assert (tmp_path / "intro.wav").is_file() and (tmp_path / "outro.wav").is_file()
    assert "Verified intro" in capsys.readouterr().out


def test_worker_shows_the_intro_voice_calls(tmp_path, capsys):
    voice = FakeVoice(SENTENCE, "Kruz", INTRO, OUTRO)
    voice.record(tmp_path, plan_with_cards())
    tools = [
        (event[2].id, event[2].name, event[2].status)
        for line in capsys.readouterr().out.splitlines()
        if (event := progress(line, 1)) and event[2] and event[2].status != "running"
    ]
    assert tools == [
        ("voice:all-1", "say", "succeeded"),
        ("voice:1-2", "listen", "succeeded"),
        ("voice:intro-2", "listen", "rejected"),
        ("voice:intro-3", "say", "succeeded"),
        ("voice:intro-4", "listen", "succeeded"),
        ("voice:outro-2", "listen", "succeeded"),
    ]


def test_a_badly_said_intro_is_named(tmp_path):
    voice = FakeVoice(SENTENCE, "Kruz", "Krach", "Kruz", spelling="")
    with pytest.raises(VoiceRejected, match=r"^intro is not said clearly$") as error:
        voice.record(tmp_path, plan_with_cards())
    assert error.value.step == "intro"
    line = 'TUTOGEN_EVENT {"stage": "voice", "message": "Rejected %s"}'
    assert rejected_step(line % "intro", 1) == "voice_intro_rejected"
    assert rejected_step(line % "outro", 1) == "voice_outro_rejected"
    assert rejected_step(line % "end", 1) is None


def tone(path, seconds):
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-f", "lavfi", "-i"),
            *(f"sine=duration={seconds}", str(path)),
        ],
        check=True,
    )


def test_cards_are_written_from_the_plan_only(tmp_path):
    plan = plan_with_cards()
    plan["title"] = "Installer <7-Zip> & le lancer"
    tone(tmp_path / "intro.wav", 2)
    tone(tmp_path / "outro.wav", 1)
    bookends.prepare(plan, tmp_path, 1280, 814)
    folder = tmp_path / "bookends"
    timing = json.loads((folder / "bookends.json").read_text())
    assert timing["seconds"] == {"intro": 4.1, "outro": 4.0}
    intro = (folder / "intro/index.html").read_text()
    # Text from the plan cannot become markup.
    assert 'Installer <span class="nobreak">&lt;7-Zip&gt;</span> &amp; le' in intro
    assert bookends.shown(INTRO) in intro
    assert "window.__timelines['main']=tl" in intro
    for forbidden in ("Date.now", "Math.random", "setTimeout", "http"):
        assert forbidden not in intro
    outro = (folder / "outro/index.html").read_text()
    assert '<li class="item">Action</li>' in outro and OUTRO not in outro
    assert (folder / "outro/assets/logo.png").is_file()
    assert (folder / "outro/assets/mascot.png").is_file()


def test_no_card_without_intro_or_conclusion(tmp_path):
    (tmp_path / "bookends").mkdir()
    bookends.prepare(valid_plan(), tmp_path, 1280, 814)
    assert not (tmp_path / "bookends").exists()
    assert bookends.add(tmp_path, "sha256:" + "0" * 64) == []


def test_each_part_keeps_its_sound_in_sync():
    command = bookends.join_command({"intro": 4.1, "outro": 4.0}, 0.9, 20.5, 1280, 814)
    words = shlex.split(command)
    inputs = [words[i + 1] for i, word in enumerate(words) if word == "-i"]
    assert inputs == [
        "/tmp/intro.mp4",
        "intro.wav",
        "assets/base.mp4",
        "/tmp/outro.mp4",
        "outro.wav",
    ]
    graph = words[words.index("-filter_complex") + 1]
    assert "[0:v]" in graph and "[1:a]" in graph and "[2:v]" in graph
    assert "[2:a]" in graph and "[3:v]" in graph and "[4:a]" in graph
    assert graph.count("adelay=900:all=1") == 2
    assert "atrim=duration=20.500000" in graph
    assert graph.endswith("concat=n=3:v=1:a=1[v][a]")
    assert "+bitexact" in words


def test_every_sentence_is_said_in_one_call(tmp_path):
    """Loading the model costs more than saying a sentence: once per job."""
    voice = FakeVoice(SENTENCE, INTRO, OUTRO)
    calls = []
    bash = voice.bash
    voice.bash = lambda command, timeout=240: calls.append(command) or bash(command)
    voice.record(tmp_path, plan_with_cards())
    says = [command for command in calls if command.startswith("say ")]
    assert len(says) == 1
    assert shlex.split(says[0])[1::2] == [
        "voice/1.wav",
        "voice/intro.wav",
        "voice/outro.wav",
    ]


def test_the_mascot_grows_with_the_video():
    """A Retina recording needs a bigger mascot than 720p, and every size is filled."""
    small, large = title_sizes(720), title_sizes(1652)
    assert large["mascot_height"] > 2 * small["mascot_height"]
    text = (HERE / "prompts/titles-mascot.md").read_text().format(**large)
    assert f"{large['mascot_height']} px high" in text
    assert "{" not in text
