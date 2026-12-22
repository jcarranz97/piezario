"use client";

import {
  Button,
  Description,
  FieldError,
  Input,
  Label,
  Modal,
  Radio,
  RadioGroup,
  TextArea,
  TextField,
} from "@heroui/react";
import { useState } from "react";
import { LuPlus } from "react-icons/lu";

import { createCatalogAction } from "@/actions/catalogs.action";
import { RepoFields } from "@/components/catalogs/repo-fields";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";

/** "Piezas de Ana" → "piezas-de-ana". */
function slugify(name: string): string {
  // A pasted URL or path keeps only its last segment:
  // "https://github.com/someone/3d-catalog" → "3d-catalog".
  const last = name.replace(/\/+$/, "").split("/").pop() ?? name;
  return last
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .slice(0, 50)
    .replace(/^-+|-+$/g, "");
}

export function NewCatalogButton() {
  const { dict } = useI18n();
  const t = dict.catalogs.form;
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [source, setSource] = useState("github");
  const [state, action, pending] = useFormAction(createCatalogAction);
  // The submission whose field error the user has since edited away. An
  // invalid field blocks native submit, so it must clear on the next edit.
  const [editedAfter, setEditedAfter] = useState<number | undefined>();
  const slugError = state.stamp !== editedAfter ? state.fields?.slug : undefined;

  return (
    <>
      <Button onPress={() => setOpen(true)}>
        <LuPlus className="size-4" aria-hidden />
        {dict.catalogs.new}
      </Button>
      <Modal.Backdrop isOpen={open} onOpenChange={setOpen}>
        <Modal.Container>
          <Modal.Dialog className="w-full sm:max-w-[560px]">
            <form onSubmit={action}>
              <Modal.Header>
                <Modal.Heading>{t.title}</Modal.Heading>
              </Modal.Header>
              <Modal.Body className="flex flex-col gap-4">
                <TextField
                  name="name"
                  isRequired
                  value={name}
                  onChange={(value) => {
                    // The address follows the name while it is empty or
                    // still what the name produced; a custom one stays.
                    if (slug === "" || slug === slugify(name)) {
                      setSlug(slugify(value));
                    }
                    setName(value);
                  }}
                >
                  <Label>{t.name}</Label>
                  <Input placeholder="Piezas" />
                </TextField>
                <TextField
                  name="slug"
                  isRequired
                  value={slug}
                  onChange={(value) => {
                    setEditedAfter(state.stamp);
                    setSlug(value.includes("/") ? slugify(value) : value.toLowerCase());
                  }}
                  isInvalid={Boolean(slugError)}
                >
                  <Label>{t.slug}</Label>
                  <Input placeholder="piezas" />
                  <Description>{t.slugHelp.replace("{slug}", slug || "…")}</Description>
                  <FieldError>{slugError}</FieldError>
                </TextField>
                <TextField name="description">
                  <Label>
                    {t.description}{" "}
                    <span className="text-muted">({dict.common.optional})</span>
                  </Label>
                  <TextArea rows={2} />
                </TextField>
                <RadioGroup name="source_type" value={source} onChange={setSource}>
                  <Label>{t.source}</Label>
                  <Radio value="github">
                    <Radio.Content>
                      <Radio.Control>
                        <Radio.Indicator />
                      </Radio.Control>
                      <Label>{t.sourceGithub}</Label>
                    </Radio.Content>
                    <Description>{t.sourceGithubHelp}</Description>
                  </Radio>
                  <Radio value="hosted">
                    <Radio.Content>
                      <Radio.Control>
                        <Radio.Indicator />
                      </Radio.Control>
                      <Label>{t.sourceHosted}</Label>
                    </Radio.Content>
                    <Description>{t.sourceHostedHelp}</Description>
                  </Radio>
                  <Radio value="copy">
                    <Radio.Content>
                      <Radio.Control>
                        <Radio.Indicator />
                      </Radio.Control>
                      <Label>{t.sourceCopy}</Label>
                    </Radio.Content>
                    <Description>{t.sourceCopyHelp}</Description>
                  </Radio>
                  <Description>{t.sourceFixed}</Description>
                </RadioGroup>
                {source === "copy" && <RepoFields />}
                <FormAlert error={state.error} />
              </Modal.Body>
              <Modal.Footer>
                <Button
                  type="button"
                  variant="tertiary"
                  onPress={() => setOpen(false)}
                >
                  {dict.common.cancel}
                </Button>
                <Button type="submit" isDisabled={pending}>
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
