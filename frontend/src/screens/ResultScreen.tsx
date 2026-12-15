import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import {
  SegmentedControl,
  SegmentedControlItem,
} from "@astryxdesign/core/SegmentedControl";
import { TextArea } from "@astryxdesign/core/TextArea";
import { type FormEvent, useState } from "react";

import styles from "./Screens.module.css";

interface ResultScreenProps {
  videoUrl: string;
  sourceUrl: string;
  instruction: string;
  onInstructionChange: (instruction: string) => void;
  canRevise: boolean;
  onRevise: () => void;
  onReview: () => void;
}

export function ResultScreen({
  videoUrl,
  sourceUrl,
  instruction,
  onInstructionChange,
  canRevise,
  onRevise,
  onReview,
}: ResultScreenProps) {
  const [shown, setShown] = useState("render");
  const [videoError, setVideoError] = useState(false);
  // An instruction that was not applied is shown again.
  const [revising, setRevising] = useState(instruction !== "");
  const showsRender = shown === "render";

  return (
    <>
      <div className={styles.group}>
        <div>
          <SegmentedControl
            label="Vidéo à afficher"
            value={shown}
            onChange={(value) => {
              setShown(value);
              setVideoError(false);
            }}
          >
            <SegmentedControlItem value="render" label="Vidéo montée" />
            <SegmentedControlItem value="source" label="Source" />
          </SegmentedControl>
        </div>
        {/* biome-ignore lint/a11y/useMediaCaption: neither video has a caption track. */}
        <video
          key={shown}
          className={styles.video}
          controls
          preload="metadata"
          aria-label={showsRender ? "Aperçu du tutoriel monté" : "Enregistrement source"}
          src={showsRender ? videoUrl : sourceUrl}
          onError={() => setVideoError(true)}
        />
        {videoError && <Banner status="error" title="Cette vidéo est indisponible." />}
      </div>

      <div className={styles.actions}>
        {/* Button passes "download" to its link, but its type only knows buttons. */}
        <Button
          variant="primary"
          size="lg"
          href={videoUrl}
          label="Télécharger le MP4"
          {...{ download: "" }}
        />
        {!revising && (
          <Button
            variant="secondary"
            size="lg"
            onClick={() => setRevising(true)}
            label="Demander une retouche"
          />
        )}
        <Button
          variant="ghost"
          size="lg"
          onClick={onReview}
          label="Modifier le scénario"
        />
      </div>

      {revising && (
        <form
          className={styles.revision}
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            if (canRevise && instruction.trim()) onRevise();
          }}
        >
          <TextArea
            label="Que faut-il changer dans les titres et les zooms ?"
            placeholder="Déplacer le titre en haut à gauche"
            rows={2}
            hasAutoFocus
            value={instruction}
            onChange={onInstructionChange}
          />
          <div>
            <Button
              type="submit"
              variant="secondary"
              size="lg"
              isDisabled={!canRevise || !instruction.trim()}
              label="Appliquer la retouche"
            />
          </div>
        </form>
      )}
    </>
  );
}
