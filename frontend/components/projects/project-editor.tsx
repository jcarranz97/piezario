"use client";

import {
  AlertDialog,
  Button,
  Card,
  Description,
  Disclosure,
  Input,
  Label,
  TextArea,
  TextField,
} from "@heroui/react";
import { useState, useTransition } from "react";
import { LuRocket } from "react-icons/lu";

import { deleteProjectAction, moveProjectAction, saveReadmeAction } from "@/actions/projects.action";
import { ArchiveButton } from "@/components/projects/archive-button";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { ProjectDetail, Readme } from "@/lib/types";
import { useFormAction } from "@/lib/use-form-action";

function Field({
  name,
  label,
  value,
  help,
  type,
}: {
  name: string;
  label: string;
  value: string | null;
  help?: string;
  type?: string;
}) {
  return (
    <TextField name={name} defaultValue={value ?? ""} type={type}>
      <Label>{label}</Label>
      <Input autoComplete="off" />
      {help && <Description>{help}</Description>}
    </TextField>
  );
}

/** Edit a project the server owns: its README, its path, or remove it. */
export function ProjectEditor({
  slug,
  catalogId,
  project,
  readme,
}: {
  slug: string;
  catalogId: string;
  project: ProjectDetail;
  readme: Readme;
}) {
  const { dict } = useI18n();
  const t = dict.project.editor;
  const f = readme.fields;
  // Changes of others that a release would bring along.
  const pending = (project.head ?? 0) - (project.released_change ?? 0);
  const [saveState, save, saving] = useFormAction(saveReadmeAction);
  const [moveState, move, moving] = useFormAction(moveProjectAction);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, startDelete] = useTransition();

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <Card.Header>
          <Card.Title>{t.readme}</Card.Title>
          <Card.Description>{project.server_only ? t.readmeServerOnly : t.readmeHosted}</Card.Description>
        </Card.Header>
        <Card.Content>
          <form onSubmit={save} className="flex flex-col gap-4">
            <input type="hidden" name="project_id" value={project.id} />
            <input type="hidden" name="slug" value={slug} />
            <input type="hidden" name="change" value={readme.change ?? ""} />
            <input type="hidden" name="catalog_id" value={catalogId} />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field name="title" label={t.title} value={f.title} />
              <Field name="status" label={t.status} value={f.status} help={t.statusHelp} />
              <div className="sm:col-span-2">
                <Field name="description" label={t.description} value={f.description} help={t.descriptionHelp} />
              </div>
              <Field name="tags" label={t.tags} value={f.tags.join(", ")} help={t.listHelp} />
              <Field name="date" label={t.date} value={f.date} type="date" />
              <Field name="materials" label={t.materials} value={f.materials.join(", ")} help={t.listHelp} />
              <Field name="printers" label={t.printers} value={f.printers.join(", ")} help={t.listHelp} />
              <Field name="profiles" label={t.profiles} value={f.profiles.join(", ")} help={t.listHelp} />
              <Field name="license" label={t.license} value={f.license} />
              <div className="sm:col-span-2">
                <Field name="source" label={t.source} value={f.source} help={t.sourceHelp} />
              </div>
            </div>
            <TextField name="body" defaultValue={readme.body}>
              <Label>{t.body}</Label>
              <TextArea rows={16} className="font-mono text-sm" />
              <Description>{t.bodyHelp}</Description>
            </TextField>
            <Disclosure defaultExpanded={readme.other_yaml !== ""}>
              <Disclosure.Heading>
                <Disclosure.Trigger className="flex items-center gap-1 text-sm font-medium">
                  {t.other}
                  <Disclosure.Indicator />
                </Disclosure.Trigger>
              </Disclosure.Heading>
              <Disclosure.Content>
                <Disclosure.Body className="pt-2">
                  <TextField name="other_yaml" defaultValue={readme.other_yaml}>
                    <Label>{t.otherLabel}</Label>
                    <TextArea rows={6} className="font-mono text-sm" placeholder={"labor_minutes: 5\nyield: 4"} />
                    <Description>{t.otherHelp}</Description>
                  </TextField>
                </Disclosure.Body>
              </Disclosure.Content>
            </Disclosure>
            <FormAlert error={saveState.error} />
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap gap-2">
                <Button type="submit" isDisabled={saving}>
                  {dict.common.save}
                </Button>
                <Button type="submit" name="publish" value="1" variant="secondary" isDisabled={saving}>
                  <LuRocket className="size-4" aria-hidden /> {t.saveAndRelease}
                </Button>
              </div>
              <p className="text-xs text-muted">
                {pending > 0 ? t.releaseBrings.replace("{n}", String(pending)) : t.saveHelp}
              </p>
            </div>
          </form>
        </Card.Content>
      </Card>

      <Card>
        <Card.Header>
          <Card.Title>{t.moveHeading}</Card.Title>
          <Card.Description>{t.moveBody}</Card.Description>
        </Card.Header>
        <Card.Content>
          <form onSubmit={move} className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <input type="hidden" name="project_id" value={project.id} />
            <input type="hidden" name="slug" value={slug} />
            <TextField name="path" defaultValue={project.path} isRequired className="flex-1">
              <Label>{t.path}</Label>
              <Input autoComplete="off" />
            </TextField>
            <Button type="submit" variant="secondary" isDisabled={moving}>
              {t.move}
            </Button>
          </form>
          <FormAlert error={moveState.error} />
        </Card.Content>
      </Card>

      <Card>
        <Card.Header>
          <Card.Title>{project.archived ? dict.project.archive.title : dict.project.archive.heading}</Card.Title>
          <Card.Description>{project.archived ? dict.project.archive.body : dict.project.archive.help}</Card.Description>
        </Card.Header>
        <Card.Content>
          <ArchiveButton projectId={project.id} slug={slug} archived={project.archived} />
        </Card.Content>
      </Card>

      <Card className="border border-danger/40">
        <Card.Header>
          <Card.Title>{t.deleteHeading}</Card.Title>
          <Card.Description>{t.deleteBody}</Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-3">
          <FormAlert error={deleteError} />
          <AlertDialog>
            <Button variant="danger" className="self-start" isDisabled={deleting}>
              {dict.common.delete}
            </Button>
            <AlertDialog.Backdrop>
              <AlertDialog.Container>
                <AlertDialog.Dialog className="sm:max-w-[420px]">
                  <AlertDialog.Header>
                    <AlertDialog.Icon status="danger" />
                    <AlertDialog.Heading>{t.deleteConfirm.replace("{title}", project.title)}</AlertDialog.Heading>
                  </AlertDialog.Header>
                  <AlertDialog.Body>
                    <p>{t.deleteBody}</p>
                  </AlertDialog.Body>
                  <AlertDialog.Footer>
                    <Button slot="close" variant="tertiary">
                      {dict.common.cancel}
                    </Button>
                    <Button
                      slot="close"
                      variant="danger"
                      onPress={() =>
                        startDelete(async () => {
                          const result = await deleteProjectAction(project.id, slug);
                          if (result?.error) setDeleteError(result.error);
                        })
                      }
                    >
                      {dict.common.delete}
                    </Button>
                  </AlertDialog.Footer>
                </AlertDialog.Dialog>
              </AlertDialog.Container>
            </AlertDialog.Backdrop>
          </AlertDialog>
        </Card.Content>
      </Card>
    </div>
  );
}
