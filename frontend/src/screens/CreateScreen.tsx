import { Button } from "@astryxdesign/core/Button";
import { FileInput } from "@astryxdesign/core/FileInput";
import { Heading } from "@astryxdesign/core/Heading";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { Text } from "@astryxdesign/core/Text";
import { type FormEvent, useEffect, useRef, useState } from "react";

import {
  checkFile,
  type Recording,
  UploadError,
  uploadRecording,
} from "../api/recordings";
import { errorMessage, PERMANENT_ERRORS } from "../uploadErrors";
import styles from "./Screens.module.css";

type UploadState =
  | { step: "ready" }
  | { step: "sending"; progress: number }
  | { step: "checking" }
  | { step: "failed"; code: string };

interface CreateScreenProps {
  /** The recording is saved, and the user has asked for its analysis. */
  onSent: (recording: Recording) => void;
  /** Absent when this browser knows no project. */
  onResume?: () => void;
}

export function CreateScreen({ onSent, onResume }: CreateScreenProps) {
  const [file, setFile] = useState<File | null>(null);
  const [state, setState] = useState<UploadState>({ step: "ready" });
  const controller = useRef<AbortController | null>(null);

  const busy = state.step === "sending" || state.step === "checking";
  const failure = state.step === "failed" ? state.code : null;

  useEffect(() => () => controller.current?.abort(), []);

  function choose(chosen: File | null) {
    const code = chosen && checkFile(chosen);
    setFile(chosen);
    setState(code ? { step: "failed", code } : { step: "ready" });
  }

  async function send(fileToSend: File) {
    const currentController = new AbortController();
    controller.current = currentController;
    setState({ step: "sending", progress: 0 });
    try {
      const recording = await uploadRecording(fileToSend, {
        signal: currentController.signal,
        onProgress: (progress) => setState({ step: "sending", progress }),
        onSent: () => setState({ step: "checking" }),
      });
      onSent(recording);
    } catch (error) {
      const code = error instanceof UploadError ? error.code : "unknown_error";
      setState({ step: "failed", code });
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (file && !busy) void send(file);
  }

  return (
    <form className={styles.create} onSubmit={submit}>
      <Heading level={1}>Nouveau tutoriel vidéo</Heading>
      <FileInput
        label="Enregistrement d’écran"
        description="MP4, 5 min et 1 Go maximum"
        placeholder="Glissez la vidéo ici ou choisissez un fichier"
        mode="dropzone"
        accept=".mp4,video/mp4"
        value={file}
        onChange={(chosen) => choose(Array.isArray(chosen) ? chosen[0] : chosen)}
        isDisabled={busy}
        status={failure ? { type: "error", message: errorMessage(failure) } : undefined}
      />
      {state.step === "sending" && (
        <ProgressBar
          label="Envoi de la vidéo"
          value={Math.floor(state.progress * 100)}
          hasValueLabel
        />
      )}
      {/* No Cancel button here: the server may already have saved the video. */}
      {state.step === "checking" && (
        <ProgressBar label="Vérification de la vidéo" isIndeterminate />
      )}
      <Text as="p">
        Pilote de test : des images de la vidéo sont envoyées à un modèle d’IA externe
        (OpenAI). N’envoyez que des vidéos dont les auteurs ont donné leur accord. Le son
        d’origine est remplacé par une voix de synthèse.
      </Text>
      <div className={styles.actions}>
        {state.step === "sending" ? (
          // The key matters: without it, React would turn this button into the submit
          // button during its own click, which would send the video again.
          <Button
            key="cancel"
            variant="secondary"
            size="lg"
            onClick={() => controller.current?.abort()}
            label="Annuler l’envoi"
          />
        ) : (
          <Button
            key="send"
            variant="primary"
            size="lg"
            type="submit"
            isDisabled={
              !file || busy || (failure !== null && PERMANENT_ERRORS.has(failure))
            }
            label={failure ? "Réessayer l’envoi" : "Lancer l’analyse"}
          />
        )}
        {onResume && !busy && (
          <Button
            variant="ghost"
            size="lg"
            onClick={onResume}
            label="Reprendre le dernier tutoriel"
          />
        )}
      </div>
    </form>
  );
}
