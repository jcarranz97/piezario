"use client";

import { Button, Description, Input, Label, Modal, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { LuCheck, LuLoader, LuPlus, LuTriangleAlert } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { AssetAdded, AssetTree } from "@/lib/types";

type Row = {
  key: number;
  file: File;
  state: "queued" | "sending" | "done" | "exists" | "failed";
  message: string | null;
};

const ACCEPT: Record<AssetTree, string> = {
  fonts: ".ttf,.otf,.woff,.woff2,LICENSE,LICENSE.txt,LICENSE.md,LICENCE,COPYING",
  icons: ".svg,.md,LICENSE,LICENSE.txt,LICENSE.md,LICENCE,COPYING",
};

/** Add fonts or icons on the server, into a folder of the tree (FR-296). */
export function AddAssetsButton({
  catalogId,
  tree,
  folders,
  initialFolder = "",
}: {
  catalogId: string;
  tree: AssetTree;
  folders: string[];
  initialFolder?: string;
}) {
  const { dict } = useI18n();
  const t = dict.assets;
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [folder, setFolder] = useState(initialFolder);
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const counter = useRef(0);
  const input = useRef<HTMLInputElement>(null);

  const patch = (key: number, change: Partial<Row>) =>
    setRows((all) => all.map((r) => (r.key === key ? { ...r, ...change } : r)));

  async function send(row: Row, replace: boolean): Promise<boolean> {
    patch(row.key, { state: "sending", message: null });
    const clean = folder.trim().replace(/^\/+|\/+$/g, "");
    const path = clean ? `${clean}/${row.file.name}` : row.file.name;
    const query = new URLSearchParams({ path });
    if (replace) query.set("replace", "true");
    try {
      const res = await fetch(`/api/catalogs/${catalogId}/assets/${tree}?${query}`, {
        method: "POST",
        headers: { "content-type": "application/octet-stream" },
        body: row.file,
      });
      const body = await res.json().catch(() => null);
      if (res.ok) {
        const added = body as AssetAdded;
        patch(row.key, { state: "done", message: added.outcome === "unchanged" ? t.unchanged : null });
        return true;
      }
      const code = body?.error?.code as string | undefined;
      patch(row.key, {
        state: code === "ASSET_EXISTS" ? "exists" : "failed",
        message: (code && dict.errors.codes[code]) || body?.error?.message || dict.errors.generic,
      });
    } catch {
      patch(row.key, { state: "failed", message: dict.errors.unreachable });
    }
    return false;
  }

  async function sendAll(files: File[]) {
    const fresh = files.map((file) => ({ key: ++counter.current, file, state: "queued" as const, message: null }));
    setRows((all) => [...all, ...fresh]);
    setBusy(true);
    let changed = false;
    for (const row of fresh) changed = (await send(row, false)) || changed;
    setBusy(false);
    if (changed) router.refresh();
  }

  return (
    <>
      <Button variant="secondary" onPress={() => setOpen(true)}>
        <LuPlus className="size-4" aria-hidden />
        {tree === "fonts" ? t.addFonts : t.addIcons}
      </Button>
      <Modal.Backdrop
        isOpen={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setRows([]);
        }}
      >
        <Modal.Container>
          <Modal.Dialog className="w-full sm:max-w-[560px]">
            <Modal.Header>
              <Modal.Heading>{tree === "fonts" ? t.addFonts : t.addIcons}</Modal.Heading>
            </Modal.Header>
            <Modal.Body className="flex flex-col gap-4">
              <p className="text-sm text-muted">{tree === "fonts" ? t.fontsHelp : t.iconsHelp}</p>
              <TextField value={folder} onChange={setFolder}>
                <Label>
                  {t.folder} <span className="text-muted">({dict.common.optional})</span>
                </Label>
                <Input placeholder={tree === "fonts" ? "Chewy" : "social"} list={`folders-${tree}`} autoComplete="off" />
                <Description>{t.folderHelp}</Description>
              </TextField>
              <datalist id={`folders-${tree}`}>
                {folders.filter(Boolean).map((f) => (
                  <option key={f} value={f} />
                ))}
              </datalist>
              <input
                ref={input}
                type="file"
                multiple
                accept={ACCEPT[tree]}
                className="hidden"
                onChange={(event) => {
                  const files = Array.from(event.target.files ?? []);
                  event.target.value = "";
                  if (files.length) void sendAll(files);
                }}
              />
              <Button variant="secondary" className="self-start" isDisabled={busy} onPress={() => input.current?.click()}>
                {t.chooseFiles}
              </Button>
              {rows.length > 0 && (
                <ul className="flex flex-col gap-2 text-sm">
                  {rows.map((row) => (
                    <li key={row.key} className="flex items-start gap-2">
                      {row.state === "done" ? (
                        <LuCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
                      ) : row.state === "failed" || row.state === "exists" ? (
                        <LuTriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                      ) : (
                        <LuLoader className="mt-0.5 size-4 shrink-0 animate-spin text-muted" aria-hidden />
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="truncate">{row.file.name}</p>
                        {row.message && <p className="text-xs text-muted">{row.message}</p>}
                      </div>
                      {row.state === "exists" && (
                        <Button
                          size="sm"
                          variant="tertiary"
                          onPress={async () => {
                            if (await send(row, true)) router.refresh();
                          }}
                        >
                          {t.replace}
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Modal.Body>
            <Modal.Footer>
              <Button variant="tertiary" onPress={() => setOpen(false)}>
                {dict.common.close}
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </>
  );
}
