"use client";

import { Checkbox, Description, Input, Label, TextField } from "@heroui/react";
import { useState } from "react";

import { useI18n } from "@/i18n/provider";
import { type CatalogImport, IMPORT_PARTS, type ImportPart } from "@/lib/types";

/** What to bring from the repository; everything, to begin with. */
function PartsChoice({ initial }: { initial: readonly ImportPart[] }) {
  const { dict } = useI18n();
  const t = dict.imports;
  const [chosen, setChosen] = useState(() => new Set(initial));
  const toggle = (part: ImportPart, on: boolean) =>
    setChosen((now) => {
      const next = new Set(now);
      if (on) next.add(part);
      else next.delete(part);
      return next;
    });
  // Projects are read with those folders, so they always bring them.
  const forced = (part: ImportPart) => part === "settings" && chosen.has("projects");
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-2 text-sm font-medium">{t.partsTitle}</legend>
      <div className="grid grid-cols-2 gap-x-4 gap-y-2">
        {IMPORT_PARTS.map((part) => {
          const on = chosen.has(part) || forced(part);
          return (
            <div key={part}>
              {on && <input type="hidden" name="parts" value={part} />}
              <Checkbox isSelected={on} isDisabled={forced(part)} onChange={(value) => toggle(part, value)}>
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                  <span className="text-sm">{t.parts[part]}</span>
                </Checkbox.Content>
              </Checkbox>
            </div>
          );
        })}
      </div>
      <p className="text-xs text-muted">{t.partsHelp}</p>
    </fieldset>
  );
}

/** Which repository to copy, for a new catalog or an empty one. */
export function RepoFields({ last = null }: { last?: CatalogImport | null }) {
  const { dict } = useI18n();
  const s = dict.sync;
  const t = dict.imports;
  return (
    <div className="flex flex-col gap-4 text-left">
      <TextField name="repo_url" isRequired defaultValue={last?.repo_url.replace(/\.git$/, "") ?? ""}>
        <Label>{s.repoUrl}</Label>
        <Input placeholder="https://github.com/owner/3d-catalog" autoComplete="off" />
      </TextField>
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField name="branch" defaultValue={last?.branch ?? "main"}>
          <Label>{s.branch}</Label>
          <Input autoComplete="off" />
        </TextField>
        <TextField name="subdirectory" defaultValue={last?.subdirectory ?? ""}>
          <Label>
            {s.subdirectory} <span className="text-muted">({dict.common.optional})</span>
          </Label>
          <Input autoComplete="off" />
          <Description>{s.subdirectoryHelp}</Description>
        </TextField>
      </div>
      <TextField name="token" type="password">
        <Label>
          {t.token} <span className="text-muted">({dict.common.optional})</span>
        </Label>
        <Input autoComplete="new-password" placeholder={last?.has_token ? "••••••••" : "github_pat_…"} />
        <Description>{last?.has_token ? t.tokenSaved : t.tokenHelp}</Description>
      </TextField>
      <PartsChoice initial={last?.parts ?? IMPORT_PARTS} />
    </div>
  );
}
