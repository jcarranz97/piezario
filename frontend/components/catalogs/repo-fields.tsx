"use client";

import { Description, Input, Label, TextField } from "@heroui/react";

import { useI18n } from "@/i18n/provider";
import type { CatalogImport } from "@/lib/types";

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
    </div>
  );
}
