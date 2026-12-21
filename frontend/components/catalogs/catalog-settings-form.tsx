"use client";

import {
  AlertDialog,
  Button,
  Card,
  Input,
  Label,
  TextArea,
  TextField,
} from "@heroui/react";
import { useState, useTransition } from "react";

import { deleteCatalogAction, updateCatalogAction } from "@/actions/catalogs.action";
import { FormAlert } from "@/components/ui/form-alert";
import { fill } from "@/i18n/format";
import { useI18n } from "@/i18n/provider";
import { useFormAction } from "@/lib/use-form-action";
import type { Catalog } from "@/lib/types";

function DeleteCatalog({ catalog }: { catalog: Catalog }) {
  const { dict } = useI18n();
  const t = dict.catalogSettings;
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  return (
    <Card className="border border-danger/40">
      <Card.Header>
        <Card.Title>{t.dangerHeading}</Card.Title>
        <Card.Description>{t.dangerBody}</Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        <FormAlert error={error} />
        <AlertDialog>
          <Button variant="danger" className="self-start" isDisabled={pending}>
            {dict.common.delete}
          </Button>
          <AlertDialog.Backdrop>
            <AlertDialog.Container>
              <AlertDialog.Dialog className="sm:max-w-[420px]">
                <AlertDialog.Header>
                  <AlertDialog.Icon status="danger" />
                  <AlertDialog.Heading>
                    {fill(t.deleteConfirmTitle, { name: catalog.name })}
                  </AlertDialog.Heading>
                </AlertDialog.Header>
                <AlertDialog.Body>
                  <p>{t.deleteConfirmBody}</p>
                </AlertDialog.Body>
                <AlertDialog.Footer>
                  <Button slot="close" variant="tertiary">
                    {dict.common.cancel}
                  </Button>
                  <Button
                    slot="close"
                    variant="danger"
                    onPress={() =>
                      startTransition(async () => {
                        const result = await deleteCatalogAction(catalog.id);
                        if (result?.error) setError(result.error);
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
  );
}

export function CatalogSettingsForm({ catalog }: { catalog: Catalog }) {
  const { dict } = useI18n();
  const t = dict.catalogSettings;
  const f = dict.catalogs.form;
  const [state, action, pending] = useFormAction(updateCatalogAction);

  return (
    <div className="flex max-w-2xl flex-col gap-6">
      <form onSubmit={action}>
        <input type="hidden" name="catalog_id" value={catalog.id} />
        <input type="hidden" name="slug" value={catalog.slug} />
        <Card>
          <Card.Header>
            <Card.Title>{t.general}</Card.Title>
          </Card.Header>
          <Card.Content className="flex flex-col gap-4">
            <TextField name="name" isRequired defaultValue={catalog.name}>
              <Label>{f.name}</Label>
              <Input />
            </TextField>
            <TextField name="description" defaultValue={catalog.description ?? ""}>
              <Label>{f.description}</Label>
              <TextArea rows={3} />
            </TextField>
            <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-sm">
              <dt className="text-muted">{t.slug}</dt>
              <dd>/{catalog.slug}</dd>
              <dt className="text-muted">{t.source}</dt>
              <dd>{dict.catalogs.sources[catalog.source_type]}</dd>
            </dl>

            <div className="mt-2">
              <h3 className="font-medium">{t.importHeading}</h3>
              <p className="text-sm text-muted">{t.importHelp}</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField name="exclude" defaultValue={catalog.exclude.join("\n")}>
                <Label>{t.exclude}</Label>
                <TextArea rows={5} className="font-mono text-sm" />
              </TextField>
              <TextField
                name="output_dirs"
                defaultValue={catalog.output_dirs.join("\n")}
              >
                <Label>{t.outputDirs}</Label>
                <TextArea rows={5} className="font-mono text-sm" />
              </TextField>
            </div>
            <FormAlert
              error={state.error}
              success={state.ok ? dict.common.saved : null}
            />
          </Card.Content>
          <Card.Footer>
            <Button type="submit" isDisabled={pending}>
              {dict.common.save}
            </Button>
          </Card.Footer>
        </Card>
      </form>

      {catalog.my_role === "owner" && <DeleteCatalog catalog={catalog} />}
    </div>
  );
}
