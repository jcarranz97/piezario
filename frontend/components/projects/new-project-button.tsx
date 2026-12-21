"use client";

import { Button, Description, Input, Label, Modal, TextField } from "@heroui/react";
import { useState } from "react";
import { LuPlus } from "react-icons/lu";

import { createProjectAction } from "@/actions/projects.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";

/** "Clip grande" → "clip-grande": a folder name the walker would accept. */
function folderName(title: string): string {
  return title
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .slice(0, 80)
    .replace(/^-+|-+$/g, "");
}

/** Create a project the server owns (FR-293, FR-055). */
export function NewProjectButton({
  catalogId,
  slug,
  github,
  categories,
}: {
  catalogId: string;
  slug: string;
  github: boolean;
  categories: string[];
}) {
  const { dict } = useI18n();
  const t = dict.projects.newForm;
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState("");
  const [name, setName] = useState("");
  const [state, action, pending] = useFormAction(createProjectAction);
  const path = [category.trim().replace(/^\/+|\/+$/g, ""), name.trim()].filter(Boolean).join("/");

  return (
    <>
      <Button variant="secondary" onPress={() => setOpen(true)}>
        <LuPlus className="size-4" aria-hidden />
        {dict.projects.newProject}
      </Button>
      <Modal.Backdrop isOpen={open} onOpenChange={setOpen}>
        <Modal.Container>
          <Modal.Dialog className="w-full sm:max-w-[560px]">
            <form onSubmit={action}>
              <input type="hidden" name="catalog_id" value={catalogId} />
              <input type="hidden" name="slug" value={slug} />
              <input type="hidden" name="path" value={path} />
              <Modal.Header>
                <Modal.Heading>{t.heading}</Modal.Heading>
              </Modal.Header>
              <Modal.Body className="flex flex-col gap-4">
                <p className="text-sm text-muted">{github ? t.githubNote : t.hostedNote}</p>
                <TextField
                  name="title"
                  isRequired
                  value={title}
                  onChange={(value) => {
                    // The folder follows the title until it is edited.
                    if (name === "" || name === folderName(title)) setName(folderName(value));
                    setTitle(value);
                  }}
                >
                  <Label>{t.title}</Label>
                  <Input placeholder="Clip grande" />
                </TextField>
                <TextField value={category} onChange={setCategory}>
                  <Label>
                    {t.category} <span className="text-muted">({dict.common.optional})</span>
                  </Label>
                  <Input placeholder="keychains" list="project-categories" autoComplete="off" />
                  <Description>{t.categoryHelp}</Description>
                </TextField>
                <datalist id="project-categories">
                  {categories.map((c) => (
                    <option key={c} value={c} />
                  ))}
                </datalist>
                <TextField isRequired value={name} onChange={setName}>
                  <Label>{t.folder}</Label>
                  <Input placeholder="clip-grande" autoComplete="off" />
                  <Description>{t.pathPreview.replace("{path}", path || "…")}</Description>
                </TextField>
                <FormAlert error={state.error} />
              </Modal.Body>
              <Modal.Footer>
                <Button type="button" variant="tertiary" onPress={() => setOpen(false)}>
                  {dict.common.cancel}
                </Button>
                <Button type="submit" isDisabled={pending || !path}>
                  {dict.common.create}
                </Button>
              </Modal.Footer>
            </form>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </>
  );
}
