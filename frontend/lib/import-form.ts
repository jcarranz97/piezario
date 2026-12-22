/** The repository fields of a form, as the API takes them. */
export function importFrom(form: FormData) {
  return {
    repo_url: String(form.get("repo_url") ?? ""),
    branch: String(form.get("branch") ?? "").trim() || "main",
    subdirectory: String(form.get("subdirectory") ?? "").trim() || null,
    parts: form.getAll("parts").map(String),
    // Omitted keeps the token of a failed attempt, if there was one.
    token: String(form.get("token") ?? "").trim() || null,
  };
}
