"""OpenAI's Responses API behind the Chat Completions calls used by `trial.py`.

Recent OpenAI models only accept tools with reasoning through the Responses API, while
other providers often offer Chat Completions only.
"""

from types import SimpleNamespace
from typing import Any

from openai import OpenAI


class ResponsesClient:
    """Serves one conversation: it keeps the model's own items, reasoning included."""

    def __init__(self, client: OpenAI) -> None:
        self.client = client
        self.items: list[Any] = []
        self.seen = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        timeout: float,
        max_completion_tokens: int | None = None,
    ) -> Any:
        for message in messages[self.seen :]:
            if message["role"] != "assistant":  # already kept, from the response
                self.items.append(to_item(message))
        self.seen = len(messages)
        response = self.client.responses.create(
            model=model,
            input=self.items,
            tools=[
                {"type": "function", "strict": False, **tool["function"]}
                for tool in tools
            ],
            store=False,
            include=["reasoning.encrypted_content"],
            timeout=timeout,
            **(
                {"max_output_tokens": max_completion_tokens}
                if max_completion_tokens
                else {}
            ),
        )
        if response.status != "completed":
            raise RuntimeError(f"response {response.status}: {response.error}")
        self.items += response.output
        calls = [
            SimpleNamespace(
                id=item.call_id,
                function=SimpleNamespace(name=item.name, arguments=item.arguments),
            )
            for item in response.output
            if item.type == "function_call"
        ]
        dump = {
            "role": "assistant",
            "content": response.output_text,
            "tool_calls": [{"id": c.id, "function": vars(c.function)} for c in calls],
        }
        message = SimpleNamespace(
            content=response.output_text,
            tool_calls=calls,
            model_dump=lambda **_: dump,
        )
        usage = response.usage
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=usage
            and SimpleNamespace(
                prompt_tokens=usage.input_tokens,
                completion_tokens=usage.output_tokens,
                prompt_tokens_details=usage.input_tokens_details,
            ),
        )


def to_item(message: dict[str, Any]) -> dict[str, Any]:
    if message["role"] == "tool":
        return {
            "type": "function_call_output",
            "call_id": message["tool_call_id"],
            "output": message["content"],
        }
    content = message["content"]
    if isinstance(content, list):
        content = [
            {"type": "input_image", "image_url": part["image_url"]["url"]}
            if part["type"] == "image_url"
            else {"type": "input_text", "text": part["text"]}
            for part in content
        ]
    return {"role": message["role"], "content": content}
