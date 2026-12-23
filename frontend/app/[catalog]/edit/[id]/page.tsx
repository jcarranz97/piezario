import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { LuArrowLeft } from "react-icons/lu";

import { ProjectEditor } from "@/components/projects/project-editor";
import { getServerI18n } from "@/i18n/server";
import { loadCatalog } from "@/lib/catalog-context";
import { getProject, getReadme } from "@/lib/projects.api";
import { projectUrl } from "@/lib/urls";

export const dynamic = "force-dynamic";

export default async function EditProjectPage({
  params,
}: {
  params: Promise<{ catalog: string; id: string }>;
}) {
  const { catalog: slug, id } = await params;
  if (!/^[0-9a-f-]{36}$/i.test(id)) notFound();
  const { token, catalog } = await loadCatalog(slug);
  const [{ dict }, project] = await Promise.all([getServerI18n(), getProject(token, id)]);
  if (!project) notFound();
  // A repository project is edited in git; its page says so.
  if (!project.editable) redirect(projectUrl(catalog.slug, project.path));
  const readme = await getReadme(token, id);

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Link
          href={projectUrl(catalog.slug, project.path)}
          className="flex items-center gap-1 text-sm text-muted hover:text-foreground"
        >
          <LuArrowLeft className="size-4" aria-hidden />
          {project.title}
        </Link>
        <h2 className="text-xl font-semibold">{dict.project.editor.heading}</h2>
      </div>
      <ProjectEditor slug={catalog.slug} catalogId={catalog.id} project={project} readme={readme} />
    </div>
  );
}
