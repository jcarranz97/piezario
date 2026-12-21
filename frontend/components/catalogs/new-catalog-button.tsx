"use client";

import {
  Button,
  Description,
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
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";

/** "Piezas de Ana" → "piezas-de-ana". */
function slugify(name: string): string {
  return name
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
}

export function NewCatalogButton() {
  const { dict } = useI18n();
  const t = dict.catalogs.form;
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [state, action, pending] = useFormAction(createCatalogAction);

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
                    setName(value);
                    if (!slugTouched) setSlug(slugify(value));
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
                    setSlugTouched(true);
                    setSlug(value.toLowerCase());
                  }}
                  isInvalid={Boolean(state.fields?.slug)}
                >
                  <Label>{t.slug}</Label>
                  <Input placeholder="piezas" />
                  <Description>
                    {state.fields?.slug ?? t.slugHelp.replace("{slug}", slug || "…")}
                  </Description>
                </TextField>
                <TextField name="description">
                  <Label>
                    {t.description}{" "}
                    <span className="text-muted">({dict.common.optional})</span>
                  </Label>
                  <TextArea rows={2} />
                </TextField>
                <RadioGroup name="source_type" defaultValue="github">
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
                  <Description>{t.sourceFixed}</Description>
                </RadioGroup>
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
