/** Same default limit as the backend, which is the one that enforces it. */
export const MAX_UPLOAD_BYTES = 1_000_000_000;

export interface Recording {
  id: string;
  project_id: string;
  size_bytes: number;
  sha256: string;
  duration_seconds: number;
}

/**
 * `code` comes from the API, or is "server_unavailable", "network_error",
 * "cancelled" or "unknown_error".
 */
export class UploadError extends Error {
  readonly code: string;

  constructor(code: string) {
    super(code);
    this.name = "UploadError";
    this.code = code;
  }
}

/** Avoids a useless upload. Returns an error code, or null if the file can be sent. */
export function checkFile(file: File): string | null {
  if (!file.name.toLowerCase().endsWith(".mp4")) return "unsupported_media_type";
  if (file.size === 0) return "empty_file";
  if (file.size > MAX_UPLOAD_BYTES) return "file_too_large";
  return null;
}

interface UploadOptions {
  signal: AbortSignal;
  /** Receives the part of the file already sent, from 0 to 1. */
  onProgress: (progress: number) => void;
  /** Called once the whole file is sent, before the server has checked it. */
  onSent: () => void;
}

/** Uses XMLHttpRequest because `fetch` cannot report upload progress in all browsers. */
export function uploadRecording(
  file: File,
  { signal, onProgress, onSent }: UploadOptions,
): Promise<Recording> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new UploadError("cancelled"));
      return;
    }

    const request = new XMLHttpRequest();
    const abort = () => request.abort();

    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.upload.onload = onSent;

    request.onload = () => {
      const body = parseJson(request.responseText);
      if (request.status === 201 && isRecording(body)) resolve(body);
      else reject(new UploadError(errorCode(request.status, body)));
    };
    request.onerror = () => reject(new UploadError("network_error"));
    request.onabort = () => reject(new UploadError("cancelled"));
    request.onloadend = () => signal.removeEventListener("abort", abort);
    signal.addEventListener("abort", abort);

    request.open("POST", "/api/recordings");
    request.setRequestHeader("Content-Type", "video/mp4");
    request.send(file);
  });
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    // For example, the proxy's response when the API is stopped.
    return null;
  }
}

function isRecording(body: unknown): body is Recording {
  return (
    typeof body === "object" &&
    body !== null &&
    "id" in body &&
    typeof body.id === "string" &&
    "project_id" in body &&
    typeof body.project_id === "string" &&
    "duration_seconds" in body &&
    typeof body.duration_seconds === "number"
  );
}

function errorCode(status: number, body: unknown): string {
  if (
    typeof body === "object" &&
    body !== null &&
    "code" in body &&
    typeof body.code === "string"
  ) {
    return body.code;
  }
  // Without a code, these statuses come from the proxy, not from the API.
  return [502, 503, 504].includes(status) ? "server_unavailable" : "unknown_error";
}
