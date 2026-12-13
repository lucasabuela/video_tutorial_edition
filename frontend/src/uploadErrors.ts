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
export const PERMANENT_ERRORS = new Set([
  "origin_not_allowed",
  "unsupported_media_type",
  "empty_file",
  "file_too_large",
  "invalid_video",
  "missing_video_track",
  "missing_audio_track",
  "video_too_long",
]);

export function errorMessage(code: string): string {
  return ERROR_MESSAGES[code] ?? DEFAULT_ERROR_MESSAGE;
}
