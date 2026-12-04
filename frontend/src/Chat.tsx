import {
  type ChangeEvent,
  type CSSProperties,
  type FormEvent,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  checkFile,
  type Recording,
  UploadError,
  uploadRecording,
} from "./api/recordings";
import logo from "./assets/centralesupelec-logo.png";
import logoInverted from "./assets/centralesupelec-logo-inverted.png";
import "./Chat.css";

type UploadState =
  | { step: "sending"; progress: number }
  | { step: "checking" }
  | { step: "done"; recording: Recording }
  | { step: "failed"; code: string };

interface Upload {
  id: number;
  file: File;
  state: UploadState;
}

const ERROR_MESSAGES: Record<string, string> = {
  unsupported_media_type: "Seuls les fichiers MP4 sont acceptés.",
  empty_file: "Ce fichier est vide.",
  file_too_large: "Cette vidéo dépasse la limite de 1 Go.",
  invalid_video: "Ce fichier n’est pas une vidéo MP4 valide.",
  missing_video_track: "Ce fichier ne contient pas d’image.",
  missing_audio_track: "Cette vidéo n’a pas de piste audio.",
  video_too_long: "Cette vidéo dure plus de 5 minutes.",
  video_check_timeout: "La vérification de la vidéo a pris trop de temps.",
  video_check_unavailable: "Le serveur ne peut pas vérifier la vidéo pour le moment.",
  too_many_uploads: "D’autres envois sont en cours. Réessayez dans quelques secondes.",
  storage_full: "Le serveur n’a plus assez de place pour cette vidéo.",
  storage_error: "Le serveur n’a pas pu enregistrer la vidéo.",
  database_unavailable:
    "La base de données est indisponible. Réessayez dans quelques instants.",
  upload_result_unknown:
    "La vidéo a peut-être été enregistrée. Un nouvel envoi pourrait créer un doublon.",
  upload_timeout: "L’envoi a pris trop de temps.",
  incomplete_upload: "La vidéo n’a pas été reçue en entier.",
  server_unavailable: "Le serveur ne répond pas. Réessayez dans quelques instants.",
  origin_not_allowed: "Le serveur n’accepte pas les envois depuis cette adresse.",
  network_error: "La connexion au serveur a été interrompue.",
  cancelled: "Envoi annulé.",
};
const DEFAULT_ERROR_MESSAGE = "Une erreur est survenue pendant l’envoi.";

/** Sending the same file again cannot fix these errors. */
const PERMANENT_ERRORS = new Set([
  "origin_not_allowed",
  "unsupported_media_type",
  "empty_file",
  "file_too_large",
  "invalid_video",
  "missing_video_track",
  "missing_audio_track",
  "video_too_long",
]);

export function Chat() {
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const nextId = useRef(0);
  const controller = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const busy = uploads.some(
    ({ state }) => state.step === "sending" || state.step === "checking",
  );

  useEffect(() => () => controller.current?.abort(), []);

  // Keeps the latest message visible, including when its result appears.
  const lastStep = uploads.at(-1)?.state.step;
  // biome-ignore lint/correctness/useExhaustiveDependencies: lastStep triggers the scroll.
  useEffect(() => {
    if (uploads.length > 0) end.current?.scrollIntoView({ block: "end" });
  }, [uploads.length, lastStep]);

  function setUploadState(id: number, state: UploadState) {
    setUploads((current) =>
      current.map((upload) => (upload.id === id ? { ...upload, state } : upload)),
    );
  }

  async function send(id: number, fileToSend: File) {
    const currentController = new AbortController();
    controller.current = currentController;
    setUploadState(id, { step: "sending", progress: 0 });
    try {
      const recording = await uploadRecording(fileToSend, {
        signal: currentController.signal,
        onProgress: (progress) => setUploadState(id, { step: "sending", progress }),
        onSent: () => setUploadState(id, { step: "checking" }),
      });
      setUploadState(id, { step: "done", recording });
    } catch (error) {
      const code = error instanceof UploadError ? error.code : "unknown_error";
      setUploadState(id, { step: "failed", code });
    }
  }

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.target.files?.[0];
    // Lets the user choose the same file again.
    event.target.value = "";
    if (!chosen) return;
    const code = checkFile(chosen);
    setFile(code ? null : chosen);
    setFileError(code && errorMessage(code));
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!file) {
      setFileError("Choisissez d’abord une vidéo MP4.");
      return;
    }
    const id = nextId.current++;
    setUploads((current) => [
      ...current,
      { id, file, state: { step: "sending", progress: 0 } },
    ]);
    setFile(null);
    void send(id, file);
  }

  return (
    <div className="chat">
      <header className="chat-header">
        <picture>
          <source srcSet={logoInverted} media="(prefers-color-scheme: dark)" />
          <img
            className="logo"
            src={logo}
            alt="CentraleSupélec, Université Paris-Saclay"
            width={1994}
            height={443}
          />
        </picture>
        <h1>tutogen</h1>
      </header>

      <main className="messages">
        <p className="message system">
          Envoyez un enregistrement d’écran commenté : un fichier MP4 avec du son, de 5
          minutes et 1 Go maximum.
        </p>
        {uploads.map((upload) => (
          <UploadMessages
            key={upload.id}
            upload={upload}
            canRetry={!busy}
            onCancel={() => controller.current?.abort()}
            onRetry={() => void send(upload.id, upload.file)}
          />
        ))}
        <div ref={end} />
      </main>

      <form className="composer" onSubmit={submit}>
        <div className="composer-row">
          <label className="button secondary">
            <input
              className="visually-hidden"
              type="file"
              accept=".mp4,video/mp4"
              aria-invalid={fileError !== null}
              aria-describedby={fileError ? "file-error" : undefined}
              onChange={chooseFile}
            />
            Choisir une vidéo
          </label>
          <span className="chosen-file">
            {file ? <FileName file={file} /> : "Aucune vidéo choisie"}
          </span>
          <button className="button" type="submit" disabled={busy}>
            Envoyer la vidéo
          </button>
        </div>
        {fileError && (
          <p className="composer-error" id="file-error" role="alert">
            {fileError}
          </p>
        )}
      </form>
    </div>
  );
}

interface UploadMessagesProps {
  upload: Upload;
  canRetry: boolean;
  onCancel: () => void;
  onRetry: () => void;
}

function UploadMessages({ upload, canRetry, onCancel, onRetry }: UploadMessagesProps) {
  const { file, state } = upload;
  return (
    <>
      <div className="message user">
        <FileName file={file} />
        {/* Stays visible once the upload is done. */}
        {state.step !== "failed" && (
          <ProgressBar
            progress={state.step === "sending" ? state.progress : 1}
            done={state.step === "done"}
          />
        )}
        {state.step === "sending" && (
          <button className="link-button" type="button" onClick={onCancel}>
            Annuler l’envoi
          </button>
        )}
      </div>
      {/* Always present, so that screen readers announce its changes. */}
      <div className="status" role="status">
        {/* No Cancel button here: the server may already have saved the video. */}
        {state.step === "checking" && (
          <p className="message system checking">Vérification de la vidéo…</p>
        )}
        {state.step === "done" && (
          <p className="message system success">
            <span aria-hidden="true">✓ </span>
            Vidéo reçue ({formatDuration(state.recording.duration_seconds)}).
          </p>
        )}
        {state.step === "failed" && (
          <div className="message system failure">
            <p>{errorMessage(state.code)}</p>
            {!PERMANENT_ERRORS.has(state.code) && (
              <button
                className="link-button"
                type="button"
                disabled={!canRetry}
                onClick={onRetry}
              >
                Réessayer l’envoi
              </button>
            )}
          </div>
        )}
      </div>
    </>
  );
}

function FileName({ file }: { file: File }) {
  return (
    <span className="file">
      <span className="file-name">{file.name}</span>
      <span className="file-size">{formatSize(file.size)}</span>
    </span>
  );
}

function ProgressBar({ progress, done }: { progress: number; done: boolean }) {
  const displayed = displayedProgress(progress);
  const percent = Math.floor(displayed * 100);
  const style = { "--progress": displayed } as CSSProperties;
  return (
    <div className={done ? "progress done" : "progress"} style={style}>
      <div
        className="progress-track"
        role="progressbar"
        aria-label="Envoi de la vidéo"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <div className="progress-fill" />
      </div>
      <span className="progress-percent">{percent} %</span>
    </div>
  );
}

/**
 * Makes the bar speed up towards the end, which feels faster than a steady pace.
 * The result is never ahead of the real progress.
 */
function displayedProgress(progress: number): number {
  return progress ** 1.5;
}

function errorMessage(code: string): string {
  return ERROR_MESSAGES[code] ?? DEFAULT_ERROR_MESSAGE;
}

function formatSize(bytes: number): string {
  if (bytes < 1e3) return `${bytes} ${bytes === 1 ? "octet" : "octets"}`;
  const [value, unit] =
    bytes >= 1e9
      ? [bytes / 1e9, "Go"]
      : bytes >= 1e6
        ? [bytes / 1e6, "Mo"]
        : [bytes / 1e3, "ko"];
  return `${value.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} ${unit}`;
}

function formatDuration(seconds: number): string {
  const total = Math.round(seconds);
  const minutes = Math.floor(total / 60);
  return minutes > 0 ? `${minutes} min ${total % 60} s` : `${total} s`;
}
