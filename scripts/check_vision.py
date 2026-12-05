# /// script
# requires-python = ">=3.13"
# dependencies = ["openai", "python-dotenv"]
# ///
"""Check which Aristote models accept an image.

Sends a solid-colour PNG, with a randomly chosen colour, to each model and asks for
its colour. A correct answer shows that the model actually sees the image, not just
that the request is accepted.

The key is read from ARISTOTE_API_KEY in the .env file at the repository root.

Usage: uv run scripts/check_vision.py
"""

import base64
import os
import random
import struct
import zlib
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

BASE_URL = "https://llm.aristote.education/v1"
MODELS = [
    "qwen-3.8-27b",
    "gemma-4-31b",
    "mistral-small-4-119b",
    "mistral-medium-latest",
]
COLOURS = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255)}


def solid_png(rgb: tuple[int, int, int], size: int = 64) -> bytes:
    """Return a PNG image of one colour, built with the standard library only."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    rows = b"".join(
        b"\x00" + bytes(rgb) * size for _ in range(size)
    )  # filter byte + pixels
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def make_client() -> OpenAI:
    """Return a client for the Aristote API, with the key read from the .env file."""
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    api_key = os.environ.get("ARISTOTE_API_KEY")
    if not api_key:
        raise SystemExit(
            "ARISTOTE_API_KEY is empty: paste your key into the .env file."
        )
    return OpenAI(base_url=BASE_URL, api_key=api_key, timeout=120)


def main() -> None:
    client = make_client()
    colour = random.choice(list(COLOURS))
    image_url = (
        "data:image/png;base64," + base64.b64encode(solid_png(COLOURS[colour])).decode()
    )
    print(f"Image colour: {colour}\n")

    for model in MODELS:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "What is the colour of this image? "
                                    "Answer with one word."
                                ),
                            },
                            {"type": "image_url", "image_url": {"url": image_url}},
                        ],
                    }
                ],
            )
            answer = (response.choices[0].message.content or "").strip()
            verdict = "OK" if colour in answer.lower() else "WRONG"
            print(f"{model}: {verdict} ({answer!r})")
        except Exception as error:  # report every model, even if one fails
            print(f"{model}: ERROR ({type(error).__name__}: {error})")


if __name__ == "__main__":
    main()
