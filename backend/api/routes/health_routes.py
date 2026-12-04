"""Health check route."""

from fastapi import APIRouter

router = APIRouter(prefix="/api/health")


@router.get("")
def health() -> dict[str, str]:
    return {"status": "ok"}
