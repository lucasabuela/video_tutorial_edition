"""The agent loop (see docs/decisions/0008-minimal-agent.md).

The model can only call two tools: `get_frame` to look at the recording and
`submit_scenario` to hand in a draft. The runtime checks every call before running it.
"""

import base64
import json
import math
from pathlib import Path
from typing import Any, TypeIs

from agent.contract import (
    AgentError,
    AgentInputs,
    AgentResult,
    FrameSource,
    Limits,
    Scenario,
    Validator,
)

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.md").read_text()
DEFAULT_MODEL = "qwen-3.8-27b"


def propose_scenario(
    inputs: AgentInputs,
    frames: FrameSource,
    schema: dict[str, Any],
    validate: Validator,
    client: Any,  # an `openai.OpenAI` client, or a fake one in tests
    model: str = DEFAULT_MODEL,
    limits: Limits = Limits(),  # noqa: B008 (a frozen dataclass: sharing it is harmless)
) -> AgentResult:
    """Run the agent until it submits a valid scenario. Raise `AgentError` otherwise."""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": first_message(inputs, limits.max_frames)},
    ]
    tools = tool_specs(schema)
    try:
        # Frames the model received before its current reply. Frames cited by the
        # previous version count: that version was checked when saved.
        received_frames = frames_cited(inputs.previous)
        sent_frames: list[
            float
        ] = []  # every frame sent during the job; a time requested twice appears twice
        for _ in range(limits.max_model_calls):
            reply = (
                client.chat.completions.create(
                    model=model,
                    messages=messages,
                    tools=tools,
                    timeout=limits.request_timeout,
                )
                .choices[0]
                .message
            )
            messages.append(assistant_message(reply))
            if not reply.tool_calls:
                messages.append(
                    {
                        "role": "user",
                        "content": "Call `get_frame` or `submit_scenario`.",
                    }
                )
                continue
            for call in reply.tool_calls:
                content, scenario = run_tool(
                    call,
                    inputs,
                    frames,
                    validate,
                    received_frames,
                    sent_frames,
                    limits.max_frames,
                )
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": content}
                )
                if scenario is not None:
                    return AgentResult(scenario=scenario, messages=messages)
            received_frames.update(
                sent_frames
            )  # the model sees this reply's frames only at its next call
    except (
        Exception
    ) as error:  # model, network, worker tools: the history is kept in every case
        raise AgentError(f"{type(error).__name__}: {error}", messages) from error
    raise AgentError(f"Limit reached: {limits.max_model_calls} model calls.", messages)


def first_message(inputs: AgentInputs, max_frames: int) -> str:
    """Untrusted content goes into delimited blocks (see the system prompt)."""
    transcript = "\n".join(
        f"[{number}] {segment.start:.1f}-{segment.end:.1f}: {segment.text}"
        for number, segment in enumerate(inputs.segments)
    )
    changes = ", ".join(f"{time:.1f}" for time in inputs.screen_changes)
    parts = [
        # Rounded down: never past the end.
        f"Recording duration: {math.floor(inputs.duration * 10) / 10:.1f} s.",
        f"You can request at most {max_frames} frames with `get_frame`.",
        f"<context>\n{inputs.context}\n</context>",
        f"<transcript>\n{transcript}\n</transcript>",
        f"<screen_changes>\n{changes}\n</screen_changes>",
    ]
    if inputs.previous is None:
        parts.append("Write the scenario.")
    else:
        previous = json.dumps(inputs.previous, ensure_ascii=False)
        parts.append(f"<previous_scenario>\n{previous}\n</previous_scenario>")
        parts.append(f"<user_comment>\n{inputs.comment or ''}\n</user_comment>")
        parts.append(
            "Revise the previous scenario according to the comment. Frames cited by "
            "the previous scenario count as received: you need not request them again."
        )
    return "\n\n".join(parts)


def tool_specs(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """The scenario's schema is used directly as the parameters of `submit_scenario`."""
    return [
        {
            "type": "function",
            "function": {
                "name": "get_frame",
                "description": (
                    "Return a screenshot of the screen recording at a given time."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "time": {"type": "number", "description": "Time in seconds."}
                    },
                    "required": ["time"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "submit_scenario",
                "description": (
                    "Hand in the scenario. If it is rejected, the errors are returned."
                ),
                "parameters": schema,
            },
        },
    ]


def assistant_message(reply: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": reply.content}
    if reply.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            for call in reply.tool_calls
        ]
    return message


def run_tool(
    call: Any,
    inputs: AgentInputs,
    frames: FrameSource,
    validate: Validator,
    received_frames: set[float],
    sent_frames: list[float],
    max_frames: int,
) -> tuple[Any, Scenario | None]:
    """Return the tool message's content, and the scenario if submitted and valid."""
    try:
        arguments = json.loads(
            call.function.arguments or "{}", parse_constant=reject_constant
        )
    except ValueError as error:  # includes json.JSONDecodeError
        return f"Error: the arguments are not valid JSON: {error}.", None
    if not isinstance(arguments, dict):
        return "Error: the arguments must be a JSON object.", None

    if call.function.name == "get_frame":
        time = arguments.get("time")
        if not is_number(time) or not 0 <= time <= inputs.duration:
            return (
                f"Error: `time` must be a number between 0 and {inputs.duration}.",
                None,
            )
        if len(sent_frames) >= max_frames:
            return (
                f"Error: limit of {max_frames} frames reached; submit the scenario "
                "with the frames already received.",
                None,
            )
        image = frames.get_frame(float(time))
        if not image:
            raise ValueError(f"get_frame({time}) returned no bytes.")
        sent_frames.append(float(time))
        return [
            {"type": "text", "text": f"Frame at {time} s:"},
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{base64.b64encode(image).decode()}"
                },
            },
        ], None

    if call.function.name == "submit_scenario":
        errors = validate(arguments) or evidence_errors(
            arguments, inputs, received_frames
        )
        if errors:
            return "The scenario was rejected:\n" + "\n".join(
                f"- {error}" for error in errors
            ), None
        return "Scenario accepted.", arguments

    return f"Error: unknown tool `{call.function.name}`.", None


def evidence_errors(
    scenario: Scenario, inputs: AgentInputs, received_frames: set[float]
) -> list[str]:
    """Check that each step cites evidence inside its interval.

    Run only on a scenario the worker found valid.
    """
    errors = []
    for index, step in enumerate(scenario["steps"], start=1):
        start, end = step["start"], step["end"]
        segments, frame_times = step["evidence"]["segments"], step["evidence"]["frames"]
        if not is_number(start) or not is_number(end):
            errors.append(f"Step {index}: start and end must be numbers.")
            continue
        if not isinstance(segments, list) or not isinstance(frame_times, list):
            errors.append(
                f"Step {index}: evidence.segments and evidence.frames must be lists."
            )
            continue
        if not segments and not frame_times:
            errors.append(f"Step {index} cites no evidence.")
        for number in segments:
            if not is_number(number) or not float(number).is_integer():
                errors.append(
                    f"Step {index}: segment number {number!r} is not an integer."
                )
            elif not 0 <= number < len(inputs.segments):
                errors.append(f"Step {index}: segment {number} does not exist.")
            elif (
                inputs.segments[int(number)].end <= start
                or inputs.segments[int(number)].start >= end
            ):
                errors.append(
                    f"Step {index}: segment {number} is outside the step "
                    f"({start}-{end} s)."
                )
        for time in frame_times:
            if not is_number(time):
                errors.append(f"Step {index}: frame time {time!r} is not a number.")
            elif not start <= time <= end:
                errors.append(
                    f"Step {index}: frame {time} s is outside the step "
                    f"({start}-{end} s)."
                )
            elif time not in received_frames:
                errors.append(
                    f"Step {index}: frame {time} s was not received "
                    "before this submission."
                )
    return errors


def reject_constant(name: str) -> None:
    """`json.loads` accepts NaN, Infinity and -Infinity, which are not JSON numbers."""
    raise ValueError(f"{name} is not allowed")


def is_number(value: Any) -> TypeIs[int | float]:
    """True for an int or a float, but not a bool (which Python counts as an int)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def frames_cited(scenario: Scenario | None) -> set[float]:
    """The frame times cited as evidence by a scenario."""
    if scenario is None:
        return set()
    return {
        float(time) for step in scenario["steps"] for time in step["evidence"]["frames"]
    }
