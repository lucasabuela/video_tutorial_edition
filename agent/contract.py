"""Types exchanged between the worker and the agent.

See docs/decisions/0008-minimal-agent.md.

The agent defines them; the worker converts its own data to them.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

Scenario = dict[str, Any]

# Returns the errors found in a scenario; an empty list means it is valid.
# Provided by the worker.
Validator = Callable[[Scenario], list[str]]


@dataclass(frozen=True)
class Segment:
    """A transcript segment. Its number is its position in `AgentInputs.segments`."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class AgentInputs:
    """What the agent knows about the recording when the job starts."""

    duration: float
    segments: list[Segment]
    screen_changes: list[float]
    context: str = ""
    previous: Scenario | None = None  # latest saved version, for a revision
    comment: str | None = None  # the user's comment, for a revision


class FrameSource(Protocol):
    """Implemented by the worker."""

    def get_frame(self, time: float) -> bytes:
        """Return the frame of the recording at `time` seconds, as JPEG bytes.

        Must succeed for any time between 0 and `AgentInputs.duration`: past the last
        frame, which the audio can outlast, return the last frame. Any exception, or an
        empty result, fails the job.
        """
        ...


@dataclass(frozen=True)
class Limits:
    max_model_calls: int = 30
    request_timeout: float = 600.0  # seconds per model call
    max_frames: int = (
        60  # images sent per job; each is sent again with every later model call
    )


@dataclass(frozen=True)
class AgentResult:
    scenario: Scenario
    messages: list[dict[str, Any]]  # full history, to be stored by the worker


class AgentError(Exception):
    """The job failed. Carries the history up to the failure."""

    def __init__(self, message: str, messages: list[dict[str, Any]]):
        super().__init__(message)
        self.messages = messages
