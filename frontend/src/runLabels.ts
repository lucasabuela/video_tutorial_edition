import type { Run } from "./api/projects";

export function statusLabel(status: Run["status"]): string {
  return {
    queued: "En attente",
    running: "En cours",
    succeeded: "Terminé",
    failed: "Échec",
  }[status];
}

export function stageLabel(stage: string): string {
  const labels: Record<string, string> = {
    queued: "En attente du worker",
    starting: "Démarrage",
    planning: "Planification",
    voice: "Génération de la voix",
    cuts: "Assemblage de la vidéo",
    overlays: "Habillage",
    rendering: "Rendu HyperFrames",
    completed: "Prêt",
    failed: "Échec",
  };
  return labels[stage] ?? "En cours";
}

export function eventLabel(message: string): string {
  if (message.startsWith("step:")) return `Phrase ${message.slice(5)} vérifiée`;
  if (message.startsWith("stage:")) return "Étape lancée";
  const tools: Record<string, string> = {
    view_frames: "Images source examinées",
    view_image: "Image examinée",
    preview: "Aperçu vérifié",
    bash: "Commande dans le conteneur",
    say: "Phrase générée",
    listen: "Phrase réécoutée",
    submit: "Résultat soumis au contrôle",
  };
  return tools[message.replace(/^tool:/, "")] ?? "Mise à jour";
}

/** The step, "intro" or "outro" that the voice could not say, or null otherwise. */
export function rejectedStep(code: string | null): string | null {
  const match = code?.match(/^voice_(?:step_(\d+)|(intro|outro))_rejected$/);
  return match?.[1] ?? match?.[2] ?? null;
}

export function failureLabel(code: string | null): string {
  const step = rejectedStep(code);
  if (step === "intro")
    return "La voix prononce mal la phrase d’introduction. Reformulez sa voix off.";
  if (step === "outro")
    return "La voix prononce mal la phrase de conclusion. Reformulez sa voix off.";
  if (step) return `La voix prononce mal la phrase ${step}. Reformulez sa voix off.`;
  const labels: Record<string, string> = {
    unsupported_pilot_recording:
      "Le serveur n’accepte que la démonstration 7-Zip floutée. Pour tester d’autres vidéos, activez TUTOGEN_PILOT_ACCEPT_ANY_RECORDING.",
    demo_recording_required: "Chargez une vidéo acceptée par ce pilote.",
    pilot_source_unavailable:
      "La vidéo de ce projet est indisponible ou a changé depuis son envoi.",
    worker_interrupted: "Le worker a été interrompu. Vous pouvez relancer l’étape.",
    invalid_scenario:
      "Vérifiez les durées, l’ordre des étapes et les champs du scénario.",
    render_rejected: "La vidéo n’a pas passé le contrôle du rendu ou de l’audio.",
    model_request_rejected: "Le fournisseur a refusé la requête envoyée à Terra.",
    model_authentication_failed: "Le fournisseur a refusé la clé API de Terra.",
    model_access_denied: "La clé API ne donne pas accès à Terra.",
    model_unavailable: "Terra est introuvable chez le fournisseur configuré.",
    model_rate_limited: "Le fournisseur a atteint sa limite de requêtes ou de quota.",
    model_budget_exceeded:
      "Terra a atteint la limite de tokens ou de coût fixée pour cette étape. Relancez-la : il lui faut parfois moins d’appels.",
    model_provider_failed: "Le fournisseur de Terra a renvoyé une erreur.",
    model_connection_failed:
      "Le worker ne parvient pas à joindre le fournisseur de Terra.",
    model_dns_failed:
      "Le worker ne parvient pas à résoudre l’adresse du fournisseur de Terra.",
    model_tls_failed: "Le worker ne parvient pas à établir une connexion TLS avec Terra.",
    model_proxy_failed: "Le proxy du worker bloque la connexion au fournisseur de Terra.",
    model_connection_timed_out: "La connexion au fournisseur de Terra a expiré.",
    model_connection_closed: "La connexion à Terra a été fermée avant sa réponse.",
  };
  return (
    (code && labels[code]) ||
    (code?.endsWith("_timed_out")
      ? "L’étape a dépassé sa durée maximale."
      : "Le traitement a échoué. Réessayez ou consultez l’historique.")
  );
}

export function kindLabel(kind: Run["kind"]): string {
  return { plan: "Analyse", edit: "Montage", revise: "Retouche" }[kind];
}
