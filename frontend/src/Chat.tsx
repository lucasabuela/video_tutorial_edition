import { useState } from "react";

import logo from "./assets/centralesupelec-logo.png";
import logoInverted from "./assets/centralesupelec-logo-inverted.png";
import { getSavedProjectId, ProjectWorkspace } from "./ProjectWorkspace";
import { CreateScreen } from "./screens/CreateScreen";
import "./Chat.css";
import "./Studio.css";

interface OpenProject {
  id: string;
  /** The user has just sent its recording, and asked for the analysis. */
  isNew: boolean;
}

export function Chat() {
  // Reopens the last project: its runs continue on the server without this page.
  const [project, setProject] = useState<OpenProject | null>(() => savedProject());
  const saved = savedProject();

  return (
    <div className="chat studio">
      <a className="studio-skip" href="#editor">
        Aller au contenu
      </a>
      <header className="chat-header studio-header">
        <span className="studio-wordmark">tutogen</span>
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
      </header>

      <main className="messages studio-main" id="editor">
        {project ? (
          <ProjectWorkspace
            key={project.id}
            projectId={project.id}
            startAnalysis={project.isNew}
            onNewProject={() => setProject(null)}
          />
        ) : (
          <CreateScreen
            onSent={(recording) => setProject({ id: recording.project_id, isNew: true })}
            onResume={saved ? () => setProject(saved) : undefined}
          />
        )}
      </main>
    </div>
  );
}

function savedProject(): OpenProject | null {
  const id = getSavedProjectId();
  return id ? { id, isNew: false } : null;
}
