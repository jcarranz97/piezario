"use client";

import {
  Button,
  Card,
  Checkbox,
  Description,
  FieldError,
  Input,
  Label,
  ListBox,
  Select,
  TextField,
} from "@heroui/react";
import { useState } from "react";

import { saveSourceAction } from "@/actions/sources.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { Catalog, Source } from "@/lib/types";
import { useFormAction } from "@/lib/use-form-action";

const INTERVALS = ["manual", "60", "360", "1440"] as const;

/** Link or update the repository. Rendered for owners only. */
export function SourceForm({
  catalog,
  source,
}: {
  catalog: Catalog;
  source: Source | null;
}) {
  const { dict } = useI18n();
  const t = dict.sync;
  const [state, action, pending] = useFormAction(saveSourceAction);
  const current = source?.sync_interval_minutes
    ? String(source.sync_interval_minutes)
    : "manual";
  const [interval, setInterval] = useState<string>(
    (INTERVALS as readonly string[]).includes(current) ? current : "manual",
  );
  const [removeToken, setRemoveToken] = useState(false);

  return (
    <form onSubmit={action}>
      <input type="hidden" name="catalog_id" value={catalog.id} />
      <input type="hidden" name="slug" value={catalog.slug} />
      <input type="hidden" name="sync_interval" value={interval} />
      {removeToken && <input type="hidden" name="remove_token" value="on" />}
      <Card>
        <Card.Header>
          <Card.Title>{t.title}</Card.Title>
          <Card.Description>{t.intro}</Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-4">
          <TextField
            name="repo_url"
            isRequired
            defaultValue={source?.repo_url.replace(/\.git$/, "") ?? ""}
            isInvalid={Boolean(state.fields?.repo_url)}
          >
            <Label>{t.repoUrl}</Label>
            <Input placeholder="https://github.com/owner/3d-catalog" autoComplete="off" />
            <Description>{t.repoUrlHelp}</Description>
            <FieldError>{state.fields?.repo_url}</FieldError>
          </TextField>
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField name="branch" defaultValue={source?.branch ?? "main"}>
              <Label>{t.branch}</Label>
              <Input autoComplete="off" />
            </TextField>
            <TextField name="subdirectory" defaultValue={source?.subdirectory ?? ""}>
              <Label>{t.subdirectory}</Label>
              <Input autoComplete="off" />
              <Description>{t.subdirectoryHelp}</Description>
            </TextField>
          </div>
          <TextField name="token" type="password">
            <Label>{t.token}</Label>
            <Input
              autoComplete="new-password"
              placeholder={source?.has_token ? "••••••••" : "github_pat_…"}
              disabled={removeToken}
            />
            <Description>{source?.has_token ? t.tokenSaved : t.tokenHelp}</Description>
          </TextField>
          {source?.has_token && (
            <Checkbox isSelected={removeToken} onChange={setRemoveToken}>
              <Checkbox.Content>
                <Checkbox.Control>
                  <Checkbox.Indicator />
                </Checkbox.Control>
                <span className="text-sm">{t.tokenRemove}</span>
              </Checkbox.Content>
            </Checkbox>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <TextField
              name="token_expires_at"
              type="date"
              defaultValue={source?.token_expires_at ?? ""}
            >
              <Label>{t.tokenExpires}</Label>
              <Input />
            </TextField>
            <div className="flex flex-col gap-1">
              <Label>{t.interval}</Label>
              <Select
                aria-label={t.interval}
                selectedKey={interval}
                onSelectionChange={(key) => setInterval(String(key))}
              >
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {INTERVALS.map((value) => (
                      <ListBox.Item key={value} id={value} textValue={t.intervals[value]}>
                        {t.intervals[value]}
                        <ListBox.ItemIndicator />
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>
            </div>
          </div>
          <FormAlert error={state.error} success={state.ok ? t.saved : null} />
        </Card.Content>
        <Card.Footer>
          <Button type="submit" isDisabled={pending}>
            {t.save}
          </Button>
        </Card.Footer>
      </Card>
    </form>
  );
}
