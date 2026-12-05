# /// script
# requires-python = ">=3.13"
# dependencies = ["openai", "python-dotenv"]
# ///
"""Check whether a model sees an image returned by a tool call.

The model is asked to call `get_frame`, then receives a solid-colour PNG as the tool's
answer, in two forms:
- inside the `tool` message itself;
- as a text `tool` message followed by a `user` message carrying the image.
For each form, a correct colour shows that the model actually sees the image.

The key is read from ARISTOTE_API_KEY in the .env file at the repository root.

Usage: uv run scripts/check_tool_image.py
"""

import base64
import random

from check_vision import COLOURS, make_client, solid_png

MODELS = ["qwen-3.8-27b", "gemma-4-31b"]
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_frame",
            "description": "Return the frame of the recording at a given time.",
            "parameters": {
                "type": "object",
                "properties": {
                    "time": {"type": "number", "description": "Time in seconds."}
                },
                "required": ["time"],
            },
        },
    }
]


def main() -> None:
    client = make_client()
    colour = random.choice(list(COLOURS))
    image = {
        "type": "image_url",
        "image_url": {
            "url": "data:image/png;base64,"
            + base64.b64encode(solid_png(COLOURS[colour])).decode()
        },
    }
    print(f"Image colour: {colour}\n")

    for model in MODELS:
        question = {
            "role": "user",
            "content": (
                "Use get_frame to look at the frame at 1.0 s, "
                "then tell me its colour in one word."
            ),
        }
        try:
            first = (
                client.chat.completions.create(
                    model=model, messages=[question], tools=TOOLS
                )
                .choices[0]
                .message
            )
        except Exception as error:
            print(f"{model}: ERROR on the first call ({type(error).__name__}: {error})")
            continue
        if not first.tool_calls:
            print(f"{model}: did not call get_frame ({first.content!r})")
            continue

        call = first.tool_calls[0]
        assistant = {
            "role": "assistant",
            "content": first.content,
            "tool_calls": [call.model_dump()],
        }
        forms = {
            "image in the tool message": [
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": [{"type": "text", "text": "Frame at 1.0 s:"}, image],
                },
            ],
            "image in a following user message": [
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": "The frame at 1.0 s is in the next message.",
                },
                {
                    "role": "user",
                    "content": [{"type": "text", "text": "Frame at 1.0 s:"}, image],
                },
            ],
        }
        for form, answer_messages in forms.items():
            try:
                reply = (
                    client.chat.completions.create(
                        model=model,
                        messages=[question, assistant, *answer_messages],
                        tools=TOOLS,
                    )
                    .choices[0]
                    .message
                )
                answer = (
                    reply.content or f"(no text; tool calls: {reply.tool_calls})"
                ).strip()
                verdict = "OK" if colour in answer.lower() else "WRONG"
                print(f"{model}, {form}: {verdict} ({answer!r})")
            except Exception as error:  # report every form, even if one fails
                print(f"{model}, {form}: ERROR ({type(error).__name__}: {error})")


if __name__ == "__main__":
    main()
