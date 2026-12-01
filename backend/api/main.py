"""FastAPI application."""

from fastapi import FastAPI

app = FastAPI(title="tutogen")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
