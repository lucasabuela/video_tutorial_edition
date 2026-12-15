export interface RunEvent {
  stage: string;
  message: string;
  at?: string;
  tool?: {
    id: string;
    name: string;
    status: "running" | "succeeded" | "failed" | "rejected";
    elapsed_ms: number | null;
  };
}

export interface Run {
  id: string;
  kind: "plan" | "edit" | "revise";
  status: "queued" | "running" | "succeeded" | "failed";
  stage: string;
  events: RunEvent[];
  scenario: Record<string, unknown> | null;
  video_url: string | null;
  error: string | null;
  parent_id: string | null;
  estimated_dollars: number | null;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail =
      typeof body === "object" && body !== null && "detail" in body ? body.detail : null;
    const code =
      typeof detail === "object" && detail !== null && "code" in detail
        ? String(detail.code)
        : null;
    const messages: Record<string, string> = {
      project_not_found: "Ce projet n’existe plus sur le serveur.",
      job_already_active: "Un traitement est déjà en cours pour ce projet.",
      unsupported_pilot_recording:
        "Le serveur n’accepte pas cette vidéo pour le pilote : seule la démonstration 7-Zip floutée est autorisée, sauf si TUTOGEN_PILOT_ACCEPT_ANY_RECORDING est activé.",
      pilot_source_unavailable: "La vidéo de ce projet est indisponible sur le serveur.",
    };
    throw new Error(
      (code && messages[code]) ||
        (typeof detail === "string" ? detail : `HTTP ${response.status}`),
    );
  }
  return response.json() as Promise<T>;
}

export async function listRuns(projectId: string): Promise<Run[]> {
  const result = await request<{ runs: Run[] }>(
    `/api/projects/${encodeURIComponent(projectId)}/runs`,
  );
  return result.runs;
}

export function startRun(
  projectId: string,
  input: {
    kind: Run["kind"];
    parent_id?: string;
    scenario?: Record<string, unknown>;
    instruction?: string;
  },
): Promise<Run> {
  return request<Run>(`/api/projects/${encodeURIComponent(projectId)}/runs`, {
    method: "POST",
    body: JSON.stringify(input),
  });
}
