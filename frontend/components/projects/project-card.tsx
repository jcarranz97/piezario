import { Card, Chip } from "@heroui/react";
import Link from "next/link";
import { LuArchive, LuBox, LuFlaskConical, LuStore } from "react-icons/lu";

import type { Dictionary } from "@/i18n/dictionaries/en";
import type { ProjectCard as Project } from "@/lib/types";
import { fileUrl, projectUrl } from "@/lib/urls";

export function ProjectCard({
  slug,
  project,
  dict,
}: {
  slug: string;
  project: Project;
  dict: Dictionary;
}) {
  const t = dict.projects;
  return (
    <Link href={projectUrl(slug, project.path)} className="group">
      <Card className="h-full overflow-hidden p-0 transition-shadow group-hover:shadow-md">
        <div className="flex aspect-[4/3] items-center justify-center bg-default">
          {project.cover_file_id ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={fileUrl(project.cover_file_id)}
              alt=""
              loading="lazy"
              className="size-full object-cover"
            />
          ) : (
            <LuBox className="size-10 text-muted" aria-hidden />
          )}
        </div>
        <Card.Content className="flex flex-col gap-2 p-3">
          {project.categories.length > 0 && (
            <p className="truncate text-xs text-muted">{project.categories.join(" / ")}</p>
          )}
          <p className="font-medium leading-snug">{project.title}</p>
          {project.description && (
            <p className="line-clamp-2 text-sm text-muted">{project.description}</p>
          )}
          <div className="mt-auto flex flex-wrap gap-1">
            {project.capabilities.map((c) => (
              <Chip key={c} size="sm" variant="soft">
                {t.capabilityLabels[c] ?? c}
              </Chip>
            ))}
            {project.places.map((place) => (
              <Chip key={place} size="sm" variant="soft" color="success" title={dict.selling.soldAt.replace("{place}", place)}>
                <LuStore className="size-3" aria-hidden /> {place}
              </Chip>
            ))}
            {project.archived && (
              <Chip size="sm" variant="tertiary">
                <LuArchive className="size-3" aria-hidden /> {dict.project.archive.title}
              </Chip>
            )}
            {project.unreleased && (
              <Chip size="sm" variant="soft" color="warning">
                <LuFlaskConical className="size-3" aria-hidden /> {dict.changes.unreleased}
              </Chip>
            )}
            {project.server_only && (
              <Chip size="sm" variant="tertiary" color="accent">
                {t.serverOnly}
              </Chip>
            )}
            {!project.has_readme && (
              <Chip size="sm" variant="tertiary" color="warning">
                {t.noReadme}
              </Chip>
            )}
          </div>
        </Card.Content>
      </Card>
    </Link>
  );
}
