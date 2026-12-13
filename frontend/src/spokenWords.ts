/** The voice garbles shorter sentences. Also checked by the worker, in `plan.py`. */
export const MIN_SPOKEN_WORDS = 5;

export function isTooShort(spoken: unknown): boolean {
  const words = String(spoken ?? "").match(/\S*[\p{L}\p{N}]\S*/gu) ?? [];
  return words.length < MIN_SPOKEN_WORDS;
}
