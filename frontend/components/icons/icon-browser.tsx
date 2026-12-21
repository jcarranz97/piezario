"use client";

import { Button, Card, Checkbox, Chip, Label, SearchField, Slider } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { LuDownload, LuExternalLink, LuGlobe, LuImage, LuPlus, LuScale } from "react-icons/lu";

import { AddAssetsButton } from "@/components/assets/add-assets-button";
import { FolderList, folderCounts, isUnder } from "@/components/assets/folder-list";
import { RemoveAssetButton } from "@/components/assets/remove-asset-button";
import { useI18n } from "@/i18n/provider";
import type { Icon, IconFolder, IconSearch, OnlineIcon } from "@/lib/types";
import { assetUrl } from "@/lib/urls";

/** What the selected folder's README says about its icons (FR-108). */
function FolderInfo({ folder }: { folder: IconFolder }) {
  const { dict } = useI18n();
  const t = dict.icons;
  if (!folder.description && !folder.tags.length && !folder.source && !folder.license && !folder.readme) {
    return null;
  }
  return (
    <Card>
      <Card.Content className="flex flex-col gap-2 text-sm">
        {folder.description && <p>{folder.description}</p>}
        <div className="flex flex-wrap items-center gap-2 text-muted">
          {folder.tags.map((tag) => (
            <Chip key={tag} size="sm" variant="soft">
              #{tag}
            </Chip>
          ))}
          {folder.license && (
            <span className="flex items-center gap-1">
              <LuScale className="size-3.5" aria-hidden />
              {folder.license}
            </span>
          )}
          {folder.source &&
            (/^https?:\/\//.test(folder.source) ? (
              <a href={folder.source} target="_blank" rel="noreferrer" className="flex items-center gap-1 hover:text-foreground">
                <LuExternalLink className="size-3.5" aria-hidden />
                {t.source}
              </a>
            ) : (
              <span>
                {t.source}: {folder.source}
              </span>
            ))}
          {folder.readme?.origin === "upload" && (
            <span className="flex items-center gap-1">
              README.md
              <RemoveAssetButton assetId={folder.readme.id} name={folder.readme.rel_path} />
            </span>
          )}
          {folder.license_file?.origin === "upload" && (
            <span className="flex items-center gap-1">
              {folder.license_file.name}
              <RemoveAssetButton assetId={folder.license_file.id} name={folder.license_file.rel_path} />
            </span>
          )}
        </div>
      </Card.Content>
    </Card>
  );
}

/** The online library's results, each savable into the selected folder (FR-109). */
function OnlineResults({ catalogId, term, folder, size }: { catalogId: string; term: string; folder: string; size: number }) {
  const { dict } = useI18n();
  const t = dict.icons;
  const router = useRouter();
  const [result, setResult] = useState<IconSearch | null>(null);
  const [items, setItems] = useState<OnlineIcon[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);

  async function load(start: number) {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/icons/search?${new URLSearchParams({ term, start: String(start) })}`);
      const body = await res.json();
      if (!res.ok) throw new Error(dict.errors.codes[body?.error?.code] ?? body?.error?.message ?? dict.errors.generic);
      const page = body as IconSearch;
      setResult(page);
      setItems((prev) => (start === 0 ? page.icons : [...prev, ...page.icons]));
    } catch (e) {
      setError(e instanceof Error ? e.message : dict.errors.generic);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setItems([]);
    setResult(null);
    if (!term.trim()) return;
    const timer = setTimeout(() => void load(0), 400);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [term]);

  async function save(icon: OnlineIcon) {
    setSaved((s) => ({ ...s, [icon.id]: "…" }));
    const res = await fetch(`/api/catalogs/${catalogId}/icons/import`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ url: icon.url, folder }),
    });
    const body = await res.json().catch(() => null);
    if (res.ok) {
      setSaved((s) => ({ ...s, [icon.id]: body.asset.rel_path }));
      router.refresh();
    } else {
      setSaved((s) => {
        const next = { ...s };
        delete next[icon.id];
        return next;
      });
      setError(dict.errors.codes[body?.error?.code] ?? body?.error?.message ?? dict.errors.generic);
    }
  }

  if (!term.trim()) return <p className="text-sm text-muted">{t.onlineHint}</p>;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {result ? t.onlineCount.replace("{count}", String(result.count)) : loading ? t.searching : ""}{" "}
        {t.savesInto.replace("{folder}", folder || t.root)}
      </p>
      {error && <p className="text-sm text-danger">{error}</p>}
      <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${Math.max(size + 32, 112)}px, 1fr))` }}>
        {items.map((icon) => (
          <Card key={icon.id} className="items-center">
            <Card.Content className="flex flex-col items-center gap-2 py-3">
              {/* Shown from the library's CDN; saved, it becomes the catalog's. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={icon.url} alt="" width={size} height={size} style={{ width: size, height: size }} />
              <p className="w-full truncate text-center text-xs">{icon.title}</p>
              {saved[icon.id] ? (
                <span className="text-xs text-success">{saved[icon.id] === "…" ? t.saving : t.saved}</span>
              ) : (
                <Button size="sm" variant="tertiary" onPress={() => void save(icon)}>
                  <LuPlus className="size-3.5" aria-hidden />
                  {t.save}
                </Button>
              )}
            </Card.Content>
          </Card>
        ))}
      </div>
      {result?.next_start != null && (
        <Button variant="secondary" className="self-center" isDisabled={loading} onPress={() => void load(result.next_start ?? 0)}>
          {t.more}
        </Button>
      )}
      <p className="text-xs text-muted">{t.onlineNote}</p>
    </div>
  );
}

/** The icons browser (FR-107 to FR-110). */
export function IconBrowser({ catalogId, icons, folders }: { catalogId: string; icons: Icon[]; folders: IconFolder[] }) {
  const { dict } = useI18n();
  const t = dict.icons;
  const [query, setQuery] = useState("");
  const [size, setSize] = useState(48);
  const [folder, setFolder] = useState("");
  const [online, setOnline] = useState(false);

  const counts = useMemo(() => {
    const known = folderCounts(icons.map((i) => i.categories));
    const seen = new Set(known.map(([p]) => p));
    // Folders with only a README still show, with nothing in them yet.
    for (const f of folders) if (f.path && !seen.has(f.path)) known.push([f.path, 0]);
    return known.sort(([a], [b]) => a.localeCompare(b));
  }, [icons, folders]);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return icons.filter((i) => isUnder(i.categories, folder) && (!q || i.rel_path.toLowerCase().includes(q)));
  }, [icons, query, folder]);
  const current = folders.find((f) => f.path === folder);

  return (
    <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <aside className="flex flex-col gap-4">
        <Card>
          <Card.Content className="flex flex-col gap-5">
            <SearchField aria-label={t.search} value={query} onChange={setQuery}>
              <SearchField.Group>
                <SearchField.SearchIcon />
                <SearchField.Input placeholder={t.search} />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>
            <Checkbox isSelected={online} onChange={setOnline}>
              <Checkbox.Content>
                <Checkbox.Control>
                  <Checkbox.Indicator />
                </Checkbox.Control>
                <Label className="flex items-center gap-1.5">
                  <LuGlobe className="size-4" aria-hidden />
                  {t.online}
                </Label>
              </Checkbox.Content>
            </Checkbox>
            <Slider aria-label={t.size} value={size} onChange={(v) => setSize(Number(v))} minValue={16} maxValue={160}>
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted">{t.size}</span>
                <Slider.Output />
              </div>
              <Slider.Track>
                <Slider.Fill />
                <Slider.Thumb />
              </Slider.Track>
            </Slider>
            <AddAssetsButton
              key={folder}
              catalogId={catalogId}
              tree="icons"
              folders={counts.map(([p]) => p)}
              initialFolder={folder}
            />
          </Card.Content>
        </Card>
        <Card>
          <Card.Content>
            <FolderList allLabel={t.all} total={icons.length} folders={counts} selected={folder} onSelect={setFolder} />
          </Card.Content>
        </Card>
      </aside>

      <div className="flex min-w-0 flex-col gap-4">
        {current && <FolderInfo folder={current} />}
        {online ? (
          <OnlineResults catalogId={catalogId} term={query} folder={folder} size={size} />
        ) : (
          <>
            <p className="text-sm text-muted">
              {shown.length === 1 ? t.countOne : t.count.replace("{count}", String(shown.length))}
            </p>
            {shown.length === 0 ? (
              <Card variant="transparent" className="py-16 text-center">
                <Card.Content className="flex flex-col items-center gap-3">
                  <LuImage className="size-8 text-muted" aria-hidden />
                  <p className="font-medium">{icons.length === 0 ? t.emptyTitle : t.noMatches}</p>
                  {icons.length === 0 && <p className="max-w-md text-sm text-muted">{t.emptyBody}</p>}
                </Card.Content>
              </Card>
            ) : (
              <div className="grid gap-3" style={{ gridTemplateColumns: `repeat(auto-fill, minmax(${Math.max(size + 32, 112)}px, 1fr))` }}>
                {shown.map((icon) => (
                  <Card key={icon.id}>
                    <Card.Content className="flex flex-col items-center gap-2 py-3">
                      {/* An <img> never runs an SVG's scripts (FR-298). */}
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={assetUrl(icon)} alt={icon.title} width={size} height={size} style={{ width: size, height: size }} />
                      <p className="w-full truncate text-center text-xs" title={icon.rel_path}>
                        {icon.title}
                      </p>
                      <div className="flex items-center gap-1">
                        {icon.origin === "upload" && (
                          <span className="size-1.5 rounded-full bg-accent" title={dict.assets.onServer} aria-label={dict.assets.onServer} />
                        )}
                        <a
                          href={assetUrl(icon, true)}
                          className="rounded-md p-1 text-muted hover:bg-default hover:text-foreground"
                          aria-label={`${dict.assets.download} ${icon.name}`}
                          title={dict.assets.download}
                        >
                          <LuDownload className="size-3.5" aria-hidden />
                        </a>
                        {icon.origin === "upload" && <RemoveAssetButton assetId={icon.id} name={icon.name} />}
                      </div>
                    </Card.Content>
                  </Card>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
