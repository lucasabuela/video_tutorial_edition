"""The plan: steps, cuts and voice-over of a recording, and the rules they follow.

A model writes the plan (`experiments/editing_agent/plan.py`), the user corrects it,
then an edit job says and films it. This module is the only definition of its format
and rules (decision 0015):

- `Plan` checks the shape and every rule that needs nothing but the plan itself.
- `recording_errors` checks the rules that need facts about the recording: its
  duration and its still passages. They are explicit arguments, not a Pydantic
  validation context, so that no caller can forget them silently.
- `validate_plan` runs both, and `tool_parameters` gives the model's `submit` tool.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

TOLERANCE = 0.11  # seconds of gap or overlap allowed between two parts
CHARACTERS_PER_SECOND = 18  # speed of the synthetic voice, to estimate speech
MIN_SPOKEN_WORDS = 5  # the voice garbles shorter sentences (decision 0011)
# The intro and the conclusion stay short: viewers skip a long introduction.
MAX_BOOKEND_CHARACTERS = 160  # about 9 s of speech (decision 0014)
SPARE_SECONDS = 3  # still time a step may keep beyond its narration
BOOKENDS = ("intro", "outro")
# Bounds on what the API accepts, far above real plans (decision 0015): they keep
# the validation of one request short, as it runs on the API's event loop.
MAX_LABEL_CHARACTERS = 200  # titles; the prompt asks for at most eight words
MAX_NOTE_CHARACTERS = 500  # a zoom target or the reason of a cut
MAX_SPEECH_CHARACTERS = 2000  # a narration or a spoken text: about 110 s of voice
MAX_PARTS = 100  # steps, and cuts: one every 3 s of a 300 s recording

Seconds = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0)]
# Read from the plan job's row or from `still.json`: JSON arrays, hence not strict.
STILL_PASSAGES = TypeAdapter(list[tuple[Seconds, Seconds]])


_WORD_CHARACTER = re.compile(r"\w")


def spoken_words(text: str) -> int:
    """The whitespace-separated chunks with a letter or a digit: "7-Zip" is one
    word, "!!!" none. As in the frontend, frontend/src/spokenWords.ts.

    Linear in the length of the text. The regex used before, a word character
    with the non-space characters around it, backtracked quadratically on a long
    chunk without any word character.
    """
    return sum(1 for chunk in text.split() if _WORD_CHARACTER.search(chunk))


def _not_blank(value: str) -> str:
    if not value.strip():
        raise PydanticCustomError("empty_text", "is empty")
    return value


def _sayable(value: str) -> str:
    if spoken_words(value) < MIN_SPOKEN_WORDS:
        raise PydanticCustomError(
            "too_few_words",
            f"needs at least {MIN_SPOKEN_WORDS} words, the voice garbles shorter "
            "sentences",
        )
    return value


def _short(value: str) -> str:
    if len(value) > MAX_BOOKEND_CHARACTERS:
        raise PydanticCustomError(
            "too_long",
            f"has more than {MAX_BOOKEND_CHARACTERS} characters, keep it short",
        )
    return value


# Pydantic checks `max_length` before the validators, so no rule ever reads a
# longer text.
Label = Annotated[str, Field(max_length=MAX_LABEL_CHARACTERS)]
Note = Annotated[str, Field(max_length=MAX_NOTE_CHARACTERS)]
LongText = Annotated[str, Field(max_length=MAX_SPEECH_CHARACTERS)]
Title = Annotated[Label, AfterValidator(_not_blank)]
Narration = Annotated[LongText, AfterValidator(_not_blank)]
Spoken = Annotated[LongText, AfterValidator(_not_blank), AfterValidator(_sayable)]


class _Part(BaseModel):
    # Strict: a number written as text, or `true`, is an error, as before 0015.
    # Unknown fields are dropped rather than refused, so that older plans and model
    # answers with an extra field stay valid.
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


class Speech(_Part):
    """The intro or the conclusion: said on a card, not on the recording."""

    narration: Narration
    spoken: Annotated[Spoken, AfterValidator(_short)]


class Cut(_Part):
    """An interval of the recording left out of the video."""

    start: Seconds
    end: Seconds
    reason: Note

    @model_validator(mode="after")
    def _ends_after_start(self) -> Self:
        _check_interval(self.start, self.end)
        return self


class Step(_Part):
    """An interval of the recording that the video keeps, with its voice-over."""

    start: Seconds
    end: Seconds
    title: Title
    narration: Narration
    spoken: Spoken
    zoom: Note

    @property
    def speech_seconds(self) -> float:
        return len(self.spoken) / CHARACTERS_PER_SECOND

    @model_validator(mode="after")
    def _speech_fits(self) -> Self:
        _check_interval(self.start, self.end)
        length = self.end - self.start
        if self.speech_seconds > 2 * length + 1:
            raise PydanticCustomError(
                "too_much_speech",
                f"about {self.speech_seconds:.0f} s of speech for {length:.1f} s of "
                "video",
            )
        return self


def _check_interval(start: float, end: float) -> None:
    if end <= start:
        raise PydanticCustomError(
            "end_not_after_start", f"{start}-{end}: the end is not after the start"
        )


class Plan(_Part):
    """Steps and cuts cover the recording exactly once, in order."""

    title: Title
    steps: Annotated[list[Step], Field(max_length=MAX_PARTS)]
    cuts: Annotated[list[Cut], Field(max_length=MAX_PARTS)]
    # Optional, so that plans made before decision 0014 stay valid.
    intro: Speech | None = None
    outro: Speech | None = None

    @field_validator("steps")
    @classmethod
    def _steps_in_order(cls, steps: list[Step]) -> list[Step]:
        if not steps:
            raise PydanticCustomError("no_step", "there is no step")
        if any(b.start <= a.start for a, b in pairwise(steps)):
            raise PydanticCustomError(
                "not_chronological", "steps must be in chronological order"
            )
        return steps

    def as_data(self) -> dict[str, Any]:
        """The JSON saved on the job row and in `plan.json`: no absent card."""
        return self.model_dump(exclude_none=True)


@dataclass(frozen=True)
class RecordingFacts:
    """What the rules need to know about the recording.

    `still` is None when the still passages are unknown (plan jobs made before
    decision 0015): the rule about waiting is then skipped.
    """

    duration: float
    still: Sequence[tuple[float, float]] | None


Location = tuple[str | int, ...]


@dataclass(frozen=True)
class PlanError:
    """`location` is the path in the plan's JSON, with indexes from 0."""

    location: Location
    type: str
    message: str

    def __str__(self) -> str:
        return f"{describe(self.location)}: {self.message}"

    def as_data(self) -> dict[str, Any]:
        return {
            "location": list(self.location),
            "type": self.type,
            "message": self.message,
        }


class InvalidPlan(ValueError):
    def __init__(self, errors: list[PlanError]) -> None:
        super().__init__("; ".join(map(str, errors)))
        self.errors = errors


_SINGULAR = {"steps": "step", "cuts": "cut"}


def describe(location: Location) -> str:
    """("steps", 1, "spoken") -> "step 2, spoken": numbered as users count."""
    words: list[str] = []
    index = 0
    while index < len(location):
        part = location[index]
        following = location[index + 1] if index + 1 < len(location) else None
        if isinstance(part, str) and isinstance(following, int):
            words.append(f"{_SINGULAR.get(part, part)} {following + 1}")
            index += 2
        else:
            words.append(str(part))
            index += 1
    return ", ".join(words) or "plan"


def recording_errors(plan: Plan, recording: RecordingFacts) -> list[PlanError]:
    """The rules that need the recording: bounds, coverage and waiting."""
    errors: list[PlanError] = []
    duration = recording.duration
    parts: list[tuple[str, int, Step | Cut]] = [
        ("steps", index, step) for index, step in enumerate(plan.steps)
    ]
    parts += [("cuts", index, cut) for index, cut in enumerate(plan.cuts)]
    for group, index, part in parts:
        for field in ("start", "end"):
            if getattr(part, field) > duration + TOLERANCE:
                errors.append(
                    PlanError(
                        (group, index, field),
                        "beyond_recording",
                        f"is after the end of the recording, at {duration} s",
                    )
                )
    if recording.still is not None:
        for index, step in enumerate(plan.steps):
            length = step.end - step.start
            waiting = sum(
                max(0.0, min(step.end, end) - max(step.start, start))
                for start, end in recording.still
            )
            if min(waiting, length - step.speech_seconds) > SPARE_SECONDS:
                errors.append(
                    PlanError(
                        ("steps", index),
                        "too_much_waiting",
                        f"lasts {length:.1f} s, {waiting:.1f} s of it still, for "
                        f"about {step.speech_seconds:.0f} s of speech: cut the "
                        "useless waiting, and split the step if needed",
                    )
                )
    position = 0.0
    location: Location = ()
    for group, index, part in sorted(parts, key=lambda item: item[2].start):
        if abs(part.start - position) > TOLERANCE:
            errors.append(
                PlanError(
                    (group, index, "start"),
                    "gap_or_overlap",
                    f"gap or overlap between {position} and {part.start} s",
                )
            )
        position, location = part.end, (group, index, "end")
    if abs(position - duration) > TOLERANCE:
        errors.append(
            PlanError(
                location,
                "wrong_end",
                f"the plan ends at {position} s, the recording at {duration} s",
            )
        )
    return errors


def validate_plan(data: Any, recording: RecordingFacts) -> Plan:
    """Return the plan, or raise `InvalidPlan` with every error found.

    The shape is checked first: the rules about the recording need a valid plan.
    """
    try:
        plan = Plan.model_validate(data)
    except ValidationError as error:
        raise InvalidPlan(
            [
                PlanError(tuple(detail["loc"]), detail["type"], detail["msg"])
                for detail in error.errors(include_url=False, include_input=False)
            ]
        ) from None
    if errors := recording_errors(plan, recording):
        raise InvalidPlan(errors)
    return plan


def tool_parameters() -> dict[str, Any]:
    """The JSON schema of the model's `submit` tool, generated from `Plan`.

    Reduced to the keywords the tool has always used (`type`, `properties`,
    `required`, `items`), with every property required: the model always writes
    the intro and the conclusion, while older plans without them stay valid. The
    numeric bounds and text rules are not sent: code checks them and returns its
    errors to the model, as before.
    """
    schema = Plan.model_json_schema()
    definitions: dict[str, Any] = schema.get("$defs", {})

    def reduce(node: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in node:
            return reduce(definitions[node["$ref"].rsplit("/", 1)[-1]])
        if "anyOf" in node:
            (choice,) = [item for item in node["anyOf"] if item.get("type") != "null"]
            return reduce(choice)
        reduced: dict[str, Any] = {"type": node["type"]}
        if "properties" in node:
            reduced["properties"] = {
                name: reduce(value) for name, value in node["properties"].items()
            }
            reduced["required"] = list(node["properties"])
        if "items" in node:
            reduced["items"] = reduce(node["items"])
        return reduced

    return reduce(schema)
