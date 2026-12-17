"""Run the 7-Zip pilot in a separate process from the HTTP API."""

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
from backend.pilot_fixture import APPROVED_SHA256
from backend.services.job_service import ClaimedJob, JobRejected, JobService, ToolCall
from backend.settings import Settings, load_development_env
from backend.storage import (
    LocalObjectStore,
    ObjectNotFound,
    ObjectStore,
    StorageError,
    create_object_store,
)

ROOT = Path(__file__).resolve().parents[2]
EXPERIMENT = ROOT / "experiments" / "editing_agent"
DEMO = ROOT / "data" / "runs" / "7zip"
SOURCE = DEMO / "source.mp4"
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


def approved_source(
    destination: Path,
    uploaded_sha256: str,
    store: ObjectStore | None = None,
    source_key: str | None = None,
) -> None:
    """Snapshot the explicitly approved source before any model processes it."""
    if uploaded_sha256 != APPROVED_SHA256:
        raise PilotError("unsupported_pilot_recording")
    if store is not None and not isinstance(store, LocalObjectStore) and source_key:
        try:
            store.download_file(source_key, destination)
        except (ObjectNotFound, StorageError):
            raise PilotError("pilot_source_unavailable") from None
    else:
        try:
            shutil.copyfile(SOURCE, destination)
        except OSError:
            raise PilotError("pilot_source_unavailable") from None
    with destination.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != APPROVED_SHA256:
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
        or not re.fullmatch(r"[1-9][0-9]{0,2}-[1-9][0-9]{0,2}", call_id)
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
    """Return the code of a step that the voice could not say."""
    if not line.startswith('TUTOGEN_EVENT {"stage": "voice", '):
        return None
    try:
        message = json.loads(line.removeprefix("TUTOGEN_EVENT ")).get("message")
    except ValueError:
        return None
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
    failure_code: str | None = None,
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
                raise PilotError(
                    known_error or failure_code or f"{active_stage}_failed"
                )
    except TimeoutError:
        raise PilotError(f"{active_stage}_timed_out") from None
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            # Drain output to let the subprocess transport close.
            await process.communicate()
            await remove_sandboxes(attempt)


def model_cost(paths: list[Path]) -> float | None:
    amounts: list[float] = []
    for path in paths:
        if path.is_file():
            amount = read_json(path).get("estimated_dollars")
            if isinstance(amount, int | float) and amount >= 0:
                amounts.append(float(amount))
    return round(sum(amounts), 4) if amounts else None


async def execute(jobs: JobService, job: ClaimedJob, artifact_dir: Path) -> None:
    if job.source_sha256 != APPROVED_SHA256:
        raise PilotError("unsupported_pilot_recording")
    attempt = uuid4().hex
    work = artifact_dir / str(job.id) / attempt
    work.mkdir(parents=True)
    model = ("--model", MODEL)
    try:
        if job.kind == "plan":
            source = work / "source.mp4"
            await asyncio.to_thread(
                approved_source, source, job.source_sha256, jobs.store, job.source_key
            )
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
            await jobs.succeed(
                job,
                read_json(plan_dir / "plan.json"),
                plan_dir,
                estimated_dollars=model_cost([plan_dir / "result.json"]),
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
            await asyncio.to_thread(
                approved_source, source, job.source_sha256, jobs.store, job.source_key
            )
            plan = work / "plan.json"
            save_json(plan, scenario)
            await script(
                jobs,
                job,
                attempt,
                "planning",
                "plan.py",
                str(source),
                "--validate-only",
                str(plan),
                failure_code="invalid_scenario",
            )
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
                *model,
                steps=len(scenario["steps"]),
            )
            costs.append(voice / "result.json")
            options = ("--project", str(voice))
        elif job.kind == "revise":
            if not job.instruction:
                raise PilotError("missing_revision_source")
            if not isinstance(jobs.store, LocalObjectStore) and job.parent_artifact_key:
                parent = work / "parent"
                try:
                    await asyncio.to_thread(
                        jobs.store.download_directory,
                        job.parent_artifact_key,
                        parent,
                    )
                except (ObjectNotFound, StorageError):
                    raise PilotError("missing_revision_source") from None
                if not (parent / "project").is_dir():
                    raise PilotError("missing_revision_source")
            else:
                if job.parent_artifact_path is None:
                    raise PilotError("missing_revision_source")
                parent = await asyncio.to_thread(job.parent_artifact_path.resolve)
                if (
                    not parent.is_relative_to(artifact_dir)
                    or not (parent / "project").is_dir()
                ):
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
        await jobs.succeed(
            job, scenario, render_dir, estimated_dollars=model_cost(costs)
        )
    finally:
        if not isinstance(jobs.store, LocalObjectStore):
            await asyncio.to_thread(shutil.rmtree, work, True)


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
    store = create_object_store(settings)
    await asyncio.to_thread(store.prepare)
    try:
        await check_schema_version(engine)
        jobs = JobService(
            create_sessions(engine),
            settings.recording.upload_dir,
            artifact_dir,
            store=store,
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
