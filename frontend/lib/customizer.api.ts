import "server-only";

import { apiGet } from "./api";
import type { CustomizerForm, CustomizerRun } from "./types";

/** A project's form, or why there is none (FR-272). */
export function getCustomizer(token: string, projectId: string): Promise<CustomizerForm> {
  return apiGet<CustomizerForm>(`/projects/${projectId}/customizer`, token);
}

/** Its recent runs, newest first (FR-280). */
export function getCustomizerRuns(token: string, projectId: string): Promise<CustomizerRun[]> {
  return apiGet<CustomizerRun[]>(`/projects/${projectId}/customizer/runs`, token);
}
