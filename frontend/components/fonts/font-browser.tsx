"use client";

import { Card, Chip, SearchField, Slider, TextArea } from "@heroui/react";
import { useMemo, useState } from "react";
import { LuDownload, LuScale, LuType } from "react-icons/lu";

import { AddAssetsButton } from "@/components/assets/add-assets-button";
import { FolderList, folderCounts, isUnder } from "@/components/assets/folder-list";
import { RemoveAssetButton } from "@/components/assets/remove-asset-button";
import { useI18n } from "@/i18n/provider";
import type { Font } from "@/lib/types";
import { assetUrl, formatBytes } from "@/lib/urls";

/**
 * The specimen browser (FR-103). One text and one size drive every row,
 * which is the only way to compare typefaces. The page emitted the
 * @font-face rules; here each row names its generated family.
 */
export function FontBrowser({ catalogId, fonts }: { catalogId: string; fonts: Font[] }) {
  const { dict } = useI18n();
  const t = dict.fonts;
  const [text, setText] = useState("");
  const [size, setSize] = useState(44);
  const [query, setQuery] = useState("");
  const [folder, setFolder] = useState("");

  const folders = useMemo(() => folderCounts(fonts.map((f) => f.categories)), [fonts]);
  const uploadFolders = useMemo(
    () => [...new Set(fonts.map((f) => f.rel_path.split("/").slice(0, -1).join("/")))].filter(Boolean),
    [fonts],
  );
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return fonts.filter(
      (f) =>
        isUnder(f.categories, folder) &&
        (!q || `${f.family} ${f.style} ${f.rel_path}`.toLowerCase().includes(q)),
    );
  }, [fonts, query, folder]);
  const preview = text.trim() || t.sample;

  return (
    <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <aside className="flex flex-col gap-4">
        <Card>
          <Card.Content className="flex flex-col gap-5">
            <TextArea
              aria-label={t.previewText}
              placeholder={t.typeSomething}
              value={text}
              onChange={(event) => setText(event.target.value)}
              rows={3}
            />
            <Slider aria-label={t.size} value={size} onChange={(v) => setSize(Number(v))} minValue={12} maxValue={96}>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted">{t.size}</span>
                <Slider.Output />
              </div>
              <Slider.Track>
                <Slider.Fill />
                <Slider.Thumb />
              </Slider.Track>
            </Slider>
            <SearchField aria-label={t.search} value={query} onChange={setQuery}>
              <SearchField.Group>
                <SearchField.SearchIcon />
                <SearchField.Input placeholder={t.search} />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>
            <AddAssetsButton catalogId={catalogId} tree="fonts" folders={uploadFolders} />
          </Card.Content>
        </Card>
        {folders.length > 0 && (
          <Card>
            <Card.Content>
              <FolderList
                allLabel={t.all}
                total={fonts.length}
                folders={folders}
                selected={folder}
                onSelect={setFolder}
              />
            </Card.Content>
          </Card>
        )}
      </aside>

      <div className="flex min-w-0 flex-col gap-3">
        <p className="text-sm text-muted">
          {shown.length === 1 ? t.countOne : t.count.replace("{count}", String(shown.length))}
        </p>
        {shown.length === 0 ? (
          <Card variant="transparent" className="py-16 text-center">
            <Card.Content className="flex flex-col items-center gap-3">
              <LuType className="size-8 text-muted" aria-hidden />
              <p className="font-medium">{fonts.length === 0 ? t.emptyTitle : t.noMatches}</p>
              {fonts.length === 0 && <p className="max-w-md text-sm text-muted">{t.emptyBody}</p>}
            </Card.Content>
          </Card>
        ) : (
          shown.map((font) => (
            <Card key={font.id} className="overflow-hidden">
              <Card.Content className="flex flex-col gap-3 py-4">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-semibold">{font.family}</span>
                  <span className="text-sm text-muted">{font.style}</span>
                  <span className="text-xs text-muted">
                    {font.rel_path} · {formatBytes(font.size_bytes)}
                  </span>
                  {font.origin === "upload" && (
                    <Chip size="sm" variant="tertiary" color="accent">
                      {dict.assets.onServer}
                    </Chip>
                  )}
                  {font.license && (
                    <a
                      href={assetUrl({ id: font.license.asset_id, content_hash: "" })}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center gap-1 text-xs text-muted hover:text-foreground"
                    >
                      <LuScale className="size-3.5" aria-hidden />
                      {font.license.label ?? dict.assets.license}
                    </a>
                  )}
                  <span className="ml-auto flex items-center gap-1">
                    <a
                      href={assetUrl(font, true)}
                      className="rounded-md p-1 text-muted hover:bg-default hover:text-foreground"
                      aria-label={`${dict.assets.download} ${font.name}`}
                      title={dict.assets.download}
                    >
                      <LuDownload className="size-3.5" aria-hidden />
                    </a>
                    {font.origin === "upload" && <RemoveAssetButton assetId={font.id} name={font.name} />}
                  </span>
                </div>
                <p
                  className="leading-tight break-words"
                  style={{ fontFamily: `"${font.css_id}", sans-serif`, fontSize: `${size}px` }}
                >
                  {preview}
                </p>
              </Card.Content>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}
