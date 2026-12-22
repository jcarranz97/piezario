import "server-only";

import { apiGet } from "./api";
import type { PrintJob } from "./types";

/** What was printed of a project, on any printer, the latest first (FR-316). */
export function getProjectPrints(token: string, projectId: string): Promise<PrintJob[]> {
  return apiGet<PrintJob[]>(`/projects/${projectId}/prints`, token);
}
