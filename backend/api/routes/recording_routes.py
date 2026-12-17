"""Recording upload route."""

import logging

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from backend.services.media_service import InvalidVideo, ProbeUnavailable
from backend.services.recording_service import (
    Recording,
    RecordingService,
    UploadRejected,
)
from backend.storage import StorageError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/recordings")

RETRY_AFTER_SECONDS = 10

# Any other code means that the video was received but is not valid (422).
STATUS_BY_CODE = {
    "invalid_content_length": status.HTTP_400_BAD_REQUEST,
    "incomplete_upload": status.HTTP_400_BAD_REQUEST,
    "upload_timeout": status.HTTP_408_REQUEST_TIMEOUT,
    "file_too_large": 413,
    "unsupported_media_type": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    "storage_error": status.HTTP_500_INTERNAL_SERVER_ERROR,
    "video_check_unavailable": status.HTTP_500_INTERNAL_SERVER_ERROR,
    "too_many_uploads": status.HTTP_503_SERVICE_UNAVAILABLE,
    "database_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    # The video and its project may have been saved.
    "upload_result_unknown": status.HTTP_503_SERVICE_UNAVAILABLE,
    "storage_full": status.HTTP_507_INSUFFICIENT_STORAGE,
}


@router.post("", status_code=status.HTTP_201_CREATED, response_model=Recording)
async def upload_recording(request: Request) -> Recording | JSONResponse:
    """Receives an MP4 file as the raw request body.

    The body is not a form: FastAPI would save the whole form to disk before
    calling this function, so the size limit would be checked too late.
    """
    # Required, not just expected: browsers let any website send a form to this
    # API, but ask for permission (CORS) before sending this content type.
    content_type = request.headers.get("content-type", "")
    if content_type.partition(";")[0].strip().lower() != "video/mp4":
        return _error("unsupported_media_type")

    declared_size = None
    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not (content_length.isascii() and content_length.isdigit()):
            return _error("invalid_content_length")
        declared_size = int(content_length)

    service: RecordingService = request.app.state.recording_service
    try:
        return await service.save(request.stream(), declared_size)
    except (UploadRejected, InvalidVideo) as error:
        return _error(error.code)
    except ClientDisconnect:
        # Cancelled upload or lost connection: nobody will read this response.
        return _error("incomplete_upload")
    except ProbeUnavailable:
        logger.exception("Cannot check recordings: is ffprobe installed?")
        return _error("video_check_unavailable")
    except (OSError, StorageError):
        logger.exception("Cannot store the recording")
        return _error("storage_error")


def _error(code: str) -> JSONResponse:
    headers = (
        {"Retry-After": str(RETRY_AFTER_SECONDS)}
        if code == "too_many_uploads"
        else None
    )
    return JSONResponse(
        {"code": code}, status_code=STATUS_BY_CODE.get(code, 422), headers=headers
    )
