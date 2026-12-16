"""Run the editing pilot in a separate process from the HTTP API."""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from backend.database.engine import create_engine, create_sessions, database_url
from backend.database.schema_version import check_schema_version
from backend.pilot_fixture import pilot_accepts
from backend.plan.format import STILL_PASSAGES, Plan
from backend.services.job_service import ClaimedJob, JobRejected, JobService, ToolCall
from backend.settings import Settings, load_development_env

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = ROOT / "experiments" / "editing_agent"
MODEL = "gpt-6.1-terra"
STAGE_TIMEOUT = 15 * 60
# trial.py checks its own 1800 s limit before each model call, so one call (300 s) and
# the final render (900 s) can still follow it. The worker waits longer, so that
# trial.py stops itself and writes its history and costs (test_pipeline.py checks it).
OVERLAYS_TIMEOUT = 55 * 60
HEARTBEAT_INTERVAL = 15
# Failed heartbeats tolerated in a row: 2 minutes, well under the 5 minutes after which
# `recover_stale` takes the job back.
HEARTBEAT_FAILURES = 8
RETRY_DELAY = 1  # seconds before retrying an unreachable database, doubled each time
MAX_RETRY_DELAY = 60
DOCKER_LABEL = "tutogen.job"
PROGRESS_STAGES = {"planning", "voice", "cuts", "overlays", "rendering"}
TOOLS = {
    "view_frames",
    "view_image",
    "view_video",
    "preview",
    "bash",
    "say",
    "listen",
    "submit",
}
TOOL_STATES = {"running", "succeeded", "failed", "rejected"}
PROVIDER_ERRORS = {
    400: "model_request_rejected",
    401: "model_authentication_failed",
    403: "model_access_denied",
    404: "model_unavailable",
    413: "model_request_rejected",
    422: "model_request_rejected",
    429: "model_rate_limited",
}
CONNECTION_ERRORS = {
    "dns": "model_dns_failed",
    "tls": "model_tls_failed",
    "proxy": "model_proxy_failed",
    "timeout": "model_connection_timed_out",
    "disconnected": "model_connection_closed",
}
STAGE_ALIASES = {"plan": "planning", "edit": "overlays"}
TRANSITIONS = {
    "Building paced base video": "cuts",
    "Checks passed; rendering": "rendering",
    "Checking preserved voice": "rendering",
}
logger = logging.getLogger(__name__)


class PilotError(Exception):
    """An error which can be returned to the frontend as a stable code."""


def approved_source(destination: Path, job: ClaimedJob, accept_any: bool) -> None:
    """Snapshot the uploaded recording before any model processes it.

    The copy is checked against the digest saved at upload, so the scripts work on
    exactly the recording that the pilot accepted.
    """
    if not pilot_accepts(job.source_sha256, accept_any):
        raise PilotError("unsupported_pilot_recording")
    try:
        shutil.copyfile(job.source_path, destination)
    except OSError:
        raise PilotError("pilot_source_unavailable") from None
    with destination.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != job.source_sha256:
            raise PilotError("pilot_source_unavailable")


def read_json(path: Path) -> dict[str, Any]:
    data: Any = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise PilotError("invalid_pilot_output")
    return data


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


async def remove_sandboxes(attempt: str) -> None:
    """Clean up only containers owned by this attempt after an interrupted script."""
    try:
        async with asyncio.timeout(15):
            query = await asyncio.create_subprocess_exec(
                "docker",
                "ps",
                "-aq",
                "--filter",
                f"label={DOCKER_LABEL}={attempt}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            output, _ = await query.communicate()
            ids = output.decode().split()
            if ids:
                remove = await asyncio.create_subprocess_exec(
                    "docker",
                    "rm",
                    "-f",
                    *ids,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await remove.wait()
    except (OSError, TimeoutError):
        logger.warning("Could not clean up Docker containers for attempt %s", attempt)


def progress(line: str, steps: int) -> tuple[str, str, ToolCall | None] | None:
    """Recognize only worker-owned event labels, never model or tool output."""
    if not line.startswith("TUTOGEN_EVENT "):
        return None
    try:
        event = json.loads(line.removeprefix("TUTOGEN_EVENT "))
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    name = event.get("stage")
    message = event.get("message")
    if not isinstance(name, str) or not isinstance(message, str):
        return None
    name = STAGE_ALIASES.get(name, name)
    if name not in PROGRESS_STAGES:
        return None
    if message == "tool":
        tool = parse_tool(event, name)
        return (name, f"tool:{tool.name}", tool) if tool else None
    if next_stage := TRANSITIONS.get(message):
        return next_stage, f"stage:{next_stage}", None
    if message == f"stage:{name}":
        return name, message, None
    if match := re.fullmatch(r"Verified step ([1-9][0-9]?)", message):
        index = int(match[1])
        if name == "voice" and 0 < index <= steps:
            return name, f"step:{index}/{steps}", None
    return None


def parse_tool(event: dict[str, Any], stage: str) -> ToolCall | None:
    tool, call_id = event.get("tool"), event.get("call_id")
    state, elapsed = event.get("state"), event.get("elapsed_ms")
    if (
        not isinstance(tool, str)
        or tool not in TOOLS
        or not isinstance(call_id, str)
        # A model reply, or the voice's batch ("all"), intro or conclusion.
        or not re.fullmatch(
            r"(?:[1-9][0-9]{0,2}|all|intro|outro)-[1-9][0-9]{0,2}", call_id
        )
        or not isinstance(state, str)
        or state not in TOOL_STATES
    ):
        return None
    if state == "running":
        elapsed = None
    elif type(elapsed) is not int or not 0 <= elapsed <= OVERLAYS_TIMEOUT * 1000:
        return None
    return ToolCall(f"{stage}:{call_id}", tool, state, elapsed)


def rejected_step(line: str, steps: int) -> str | None:
    """Return the code of a step, the intro or the conclusion that the voice could
    not say, or `invalid_scenario` when voice.py found the plan invalid."""
    if not line.startswith('TUTOGEN_EVENT {"stage": "voice", '):
        return None
    try:
        message = json.loads(line.removeprefix("TUTOGEN_EVENT ")).get("message")
    except ValueError:
        return None
    if message == "Invalid plan":
        return "invalid_scenario"
    if message in ("Rejected intro", "Rejected outro"):
        return f"voice_{str(message).removeprefix('Rejected ')}_rejected"
    match = re.fullmatch(r"Rejected step ([1-9][0-9]?)", str(message))
    return (
        f"voice_step_{match[1]}_rejected" if match and int(match[1]) <= steps else None
    )


def model_error(line: str) -> str | None:
    if not line.startswith('TUTOGEN_EVENT {"stage": "provider", '):
        return None
    try:
        value = json.loads(line.removeprefix("TUTOGEN_EVENT "))
    except ValueError:
        return None
    if value.get("message") == "connection_failed":
        reason = value.get("reason")
        if isinstance(reason, str):
            return CONNECTION_ERRORS.get(reason, "model_connection_failed")
        return "model_connection_failed"
    if value.get("message") == "budget_exceeded":
        return "model_budget_exceeded"
    status = value.get("status")
    if value.get("message") == "request_failed" and type(status) is int:
        return PROVIDER_ERRORS.get(status, "model_provider_failed")
    return None


async def script(
    jobs: JobService,
    job: ClaimedJob,
    attempt: str,
    stage: str,
    filename: str,
    *args: str,
    steps: int = 0,
    time_limit: float = STAGE_TIMEOUT,
) -> None:
    await jobs.milestone(job, stage, f"stage:{stage}")
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"TUTOGEN_DATABASE_URL", "ARISTOTE_API_KEY"}
    }
    env["TUTOGEN_SANDBOX_LABEL"] = attempt
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-u",
        str(EXPERIMENT / filename),
        *args,
        cwd=ROOT,
        env=env,
        start_new_session=True,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        limit=256_000,
    )
    assert process.stdout is not None
    event_count = 0
    active_stage = stage
    known_error = None
    try:
        async with asyncio.timeout(time_limit):
            async for line in process.stdout:
                text = line.decode(errors="replace").strip()
                if error := model_error(text) or rejected_step(text, steps):
                    known_error = error
                event = progress(text, steps)
                if event:
                    event_stage, message, tool = event
                    if tool is None:
                        active_stage = event_stage
                    is_completion = tool is not None and tool.status != "running"
                    if (
                        message.startswith("stage:")
                        or is_completion
                        or event_count < 160
                    ):
                        await jobs.milestone(job, event_stage, message, tool)
                        if not is_completion:
                            event_count += 1
            if await process.wait():
                raise PilotError(known_error or f"{active_stage}_failed")
    except TimeoutError:
        raise PilotError(f"{active_stage}_timed_out") from None
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            # Drain output to let the subprocess transport close.
            await process.communicate()
            await remove_sandboxes(attempt)


def read_plan(plan_dir: Path) -> tuple[dict[str, Any], list[tuple[float, float]]]:
    """The accepted plan, as the backend's format, and the still passages that
    plan.py measured, kept on the job so that the API can check corrections."""
    try:
        plan = Plan.model_validate(read_json(plan_dir / "plan.json"))
        # Written by plan.py (`STILL_FILE`).
        still = STILL_PASSAGES.validate_json((plan_dir / "still.json").read_bytes())
    except (OSError, ValueError):  # ValidationError and bad JSON are ValueErrors
        raise PilotError("invalid_pilot_output") from None
    return plan.as_data(), still


def model_cost(paths: list[Path]) -> float | None:
    amounts: list[float] = []
    for path in paths:
        if path.is_file():
            amount = read_json(path).get("estimated_dollars")
            if isinstance(amount, int | float) and amount >= 0:
                amounts.append(float(amount))
    return round(sum(amounts), 4) if amounts else None


async def execute(jobs: JobService, job: ClaimedJob, artifact_dir: Path) -> None:
    if not pilot_accepts(job.source_sha256, jobs.accept_any_recording):
        raise PilotError("unsupported_pilot_recording")
    attempt = uuid4().hex
    work = artifact_dir / str(job.id) / attempt
    work.mkdir(parents=True)
    model = ("--model", MODEL)
    if job.kind == "plan":
        source = work / "source.mp4"
        await asyncio.to_thread(approved_source, source, job, jobs.accept_any_recording)
        plan_dir = work / "plan"
        await script(
            jobs,
            job,
            attempt,
            "planning",
            "plan.py",
            str(source),
            str(plan_dir),
            *model,
        )
        accepted, still = read_plan(plan_dir)
        await jobs.succeed(
            job,
            accepted,
            plan_dir,
            estimated_dollars=model_cost([plan_dir / "result.json"]),
            still_passages=still,
        )
        return
    render_dir = work / "render"
    costs = [render_dir / "result.json"]
    scenario = job.scenario
    options: tuple[str, ...]
    if scenario is None:
        raise PilotError("invalid_scenario")
    if job.kind == "edit":
        source = work / "source.mp4"
        await asyncio.to_thread(approved_source, source, job, jobs.accept_any_recording)
        # The API checked the plan when it queued the job (decision 0015), and
        # voice.py checks it again, against the still passages the plan job
        # measured: without them, it runs ffmpeg over the whole recording.
        plan = work / "plan.json"
        save_json(plan, scenario)
        still_option: tuple[str, ...] = ()
        if job.still_passages is not None:
            still_file = work / "still.json"
            still_file.write_text(json.dumps(job.still_passages))
            still_option = ("--still", str(still_file))
        voice = work / "voice"
        await script(
            jobs,
            job,
            attempt,
            "voice",
            "voice.py",
            str(source),
            str(plan),
            str(voice),
            "--mascot",
            *still_option,
            *model,
            steps=len(scenario["steps"]),
        )
        costs.append(voice / "result.json")
        options = ("--project", str(voice))
    elif job.kind == "revise":
        if job.parent_artifact_path is None or not job.instruction:
            raise PilotError("missing_revision_source")
        parent = await asyncio.to_thread(job.parent_artifact_path.resolve)
        if not parent.is_relative_to(artifact_dir) or not (parent / "project").is_dir():
            raise PilotError("missing_revision_source")
        instruction = work / "instruction.txt"
        instruction.write_text(job.instruction, encoding="utf-8")
        options = (
            "--revise-from",
            str(parent),
            "--revision-request-file",
            str(instruction),
        )
    else:
        raise PilotError("invalid_job_kind")
    await script(
        jobs,
        job,
        attempt,
        "overlays",
        "trial.py",
        "free",
        *model,
        *options,
        "--output",
        str(render_dir),
        time_limit=OVERLAYS_TIMEOUT,
    )
    if read_json(render_dir / "result.json").get("outcome") != "accepted":
        raise PilotError("render_rejected")
    if (
        not (render_dir / "final.mp4").is_file()
        or not (render_dir / "project").is_dir()
    ):
        raise PilotError("invalid_pilot_output")
    await jobs.succeed(job, scenario, render_dir, estimated_dollars=model_cost(costs))


def database_unavailable(error: BaseException) -> bool:
    """Separates a database that cannot be reached for now from a bug."""
    # `OSError` includes the `TimeoutError` raised by `asyncio.timeout`.
    return isinstance(
        error, (OperationalError, InterfaceError, PoolTimeoutError, OSError)
    ) or (isinstance(error, DBAPIError) and error.connection_invalidated)


async def keep_lease(jobs: JobService, job: ClaimedJob) -> None:
    failures = 0
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        try:
            await jobs.heartbeat(job)
        except Exception as error:
            if not database_unavailable(error) or failures == HEARTBEAT_FAILURES:
                raise
            failures += 1
            logger.warning(
                "Pilot job %s: heartbeat failed (%s)", job.id, type(error).__name__
            )
        else:
            failures = 0


async def run_claim(jobs: JobService, job: ClaimedJob, artifact_dir: Path) -> None:
    run = asyncio.create_task(execute(jobs, job, artifact_dir))
    lease = asyncio.create_task(keep_lease(jobs, job))
    try:
        done, _ = await asyncio.wait({run, lease}, return_when=asyncio.FIRST_COMPLETED)
        if run in done:
            await run
        else:
            await lease
    except asyncio.CancelledError:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        with suppress(JobRejected):
            await jobs.fail(job, "worker_interrupted")
        raise
    except JobRejected as error:
        if error.code != "lease_lost":
            raise
        logger.warning("Pilot job %s lost its lease", job.id)
    except PilotError as error:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        logger.warning("Pilot job %s: %s", job.id, error)
        with suppress(JobRejected):
            await jobs.fail(job, str(error))
    except Exception as error:
        # The scripts can contain provider errors. Log only the type, never their text.
        logger.error("Pilot job %s failed: %s", job.id, type(error).__name__)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        with suppress(JobRejected):
            await jobs.fail(job, "generation_failed")
    finally:
        for task in (run, lease):
            task.cancel()
        await asyncio.gather(run, lease, return_exceptions=True)


async def serve() -> None:
    load_development_env()
    settings = Settings.from_env()
    engine = create_engine(database_url())
    artifact_dir = await asyncio.to_thread(settings.artifact_dir.resolve)
    try:
        await check_schema_version(engine)
        jobs = JobService(
            create_sessions(engine),
            settings.recording.upload_dir,
            artifact_dir,
            settings.pilot_accept_any_recording,
        )
        delay = RETRY_DELAY
        while True:
            try:
                await jobs.recover_stale()
                job = await jobs.claim_next()
                if job is not None:
                    # A job whose failure cannot be saved stays `running` until
                    # `recover_stale` takes it back.
                    await run_claim(jobs, job, artifact_dir)
            except Exception as error:
                if not database_unavailable(error):
                    raise
                logger.warning(
                    "Database unavailable (%s), retrying in %s s",
                    type(error).__name__,
                    delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, MAX_RETRY_DELAY)
                continue
            delay = RETRY_DELAY
            if job is None:
                await asyncio.sleep(2)
    finally:
        await engine.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with suppress(asyncio.CancelledError, KeyboardInterrupt):
        asyncio.run(serve_until_stopped())


async def serve_until_stopped() -> None:
    loop = asyncio.get_running_loop()
    worker = asyncio.create_task(serve())
    loop.add_signal_handler(signal.SIGTERM, worker.cancel)
    try:
        await worker
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


if __name__ == "__main__":
    main()
