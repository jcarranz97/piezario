import { GeneratedPart } from "@/components/lab/generated-part";
import { Lab } from "@/components/lab/lab";
import { loadCatalog } from "@/lib/catalog-context";
import { isUuidLike } from "@/lib/urls";

export const dynamic = "force-dynamic";

/** The Lab tab: slice a file with the catalog's presets and look at it (FR-304). */
export default async function LabPage({
  params,
  searchParams,
}: {
  params: Promise<{ catalog: string }>;
  searchParams: Promise<{ kind?: string; file?: string; run?: string }>;
}) {
  const [{ catalog: slug }, query] = await Promise.all([params, searchParams]);
  const { catalog } = await loadCatalog(slug);
  const kind = query.kind === "project" || query.kind === "run" ? query.kind : null;
  const file = query.file && isUuidLike(query.file) ? query.file : null;
  // "Generate in the Lab": follow the run, then open what it made.
  if (!file && query.run && isUuidLike(query.run)) {
    return <GeneratedPart key={query.run} slug={catalog.slug} runId={query.run} />;
  }
  return <Lab catalogId={catalog.id} slug={catalog.slug} kind={kind} fileId={file} />;
}
