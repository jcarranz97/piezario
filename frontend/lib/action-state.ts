/** The result every form action returns. Shared by server and client. */
export type ActionState = {
  ok: boolean;
  error: string | null;
  /** Per-field messages from a 422, keyed by field name. */
  fields?: Record<string, string>;
  /** Free-form payload for a successful action. */
  data?: Record<string, string>;
  /** Changes on every submission, so forms can reset after success. */
  stamp?: number;
};

export const IDLE: ActionState = { ok: false, error: null };
