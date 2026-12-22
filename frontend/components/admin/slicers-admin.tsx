"use client";

import { Alert, Button, Card, Chip, Label, ListBox, Select, Spinner } from "@heroui/react";
import { useCallback, useEffect, useState } from "react";
import { LuCheck, LuDownload, LuExternalLink, LuPlay, LuTrash2 } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import { formatDateTime } from "@/lib/format";
import type { SlicerFamily, SlicerRelease, SlicerVersion } from "@/lib/types";
import { formatBytes } from "@/lib/urls";

const API = "/api/slicing/admin";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API}/${path}`, { cache: "no-store", ...init });
  if (r.status === 204) return undefined as T;
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error(body?.error?.message ?? `HTTP ${r.status}`);
  return body as T;
}

/**
 * Admin → Slicers (FR-318, FR-319): which version of each slicer the
 * server runs, and installing, testing, switching and removing versions.
 */
export function SlicersAdmin({ initial }: { initial: SlicerFamily[] }) {
  const { dict } = useI18n();
  const t = dict.slicers;
  const [families, setFamilies] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    call<SlicerFamily[]>("slicers").then(setFamilies).catch((e: Error) => setError(e.message));
  }, []);

  const busy = families.some((f) => f.versions.some((v) => v.status === "installing" || v.status === "testing"));
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(refresh, 2500);
    return () => clearInterval(timer);
  }, [busy, refresh]);

  async function act(promise: Promise<unknown>) {
    setError(null);
    try {
      await promise;
    } catch (e) {
      setError((e as Error).message);
    }
    refresh();
  }

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h2 className="text-xl font-semibold">{t.title}</h2>
        <p className="max-w-3xl text-sm text-muted">{t.help}</p>
      </div>
      {error && (
        <Alert status="danger">
          <Alert.Content>
            <Alert.Description>{error}</Alert.Description>
          </Alert.Content>
        </Alert>
      )}
      {families.map((f) => (
        <FamilyCard key={f.key} family={f} act={act} />
      ))}
    </div>
  );
}

function FamilyCard({ family, act }: { family: SlicerFamily; act: (p: Promise<unknown>) => Promise<void> }) {
  const { dict } = useI18n();
  const t = dict.slicers;
  const [releases, setReleases] = useState<SlicerRelease[] | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function loadReleases() {
    setLoading(true);
    setError(null);
    try {
      const list = await call<SlicerRelease[]>(`slicers/${family.key}/releases`);
      setReleases(list);
      setTag(list.find((r) => !r.installed && !r.prerelease)?.tag ?? null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const shown = family.versions.filter((v) => v.status !== "removed");
  const chosen = releases?.find((r) => r.tag === tag) ?? null;

  return (
    <Card>
      <Card.Header>
        <Card.Title className="flex flex-wrap items-center gap-2">
          {family.label}
          {family.active ? (
            <Chip size="sm" color="success" variant="soft">
              {t.activeVersion.replace("{v}", family.active.version)}
            </Chip>
          ) : (
            <Chip size="sm" variant="soft">
              {t.none}
            </Chip>
          )}
        </Card.Title>
        <Card.Description>
          <a
            href={`https://github.com/${family.repo}/releases`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 hover:underline"
          >
            github.com/{family.repo} <LuExternalLink className="size-3" aria-hidden />
          </a>
        </Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-4">
        {shown.length > 0 && (
          <ul className="flex flex-col divide-y divide-separator rounded-lg border border-separator">
            {shown.map((v) => (
              <VersionRow key={v.id} v={v} act={act} />
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-end gap-2">
          {releases === null ? (
            <Button size="sm" variant="secondary" onPress={loadReleases} isDisabled={loading}>
              {loading ? <Spinner size="sm" /> : <LuDownload aria-hidden />}
              {t.install}
            </Button>
          ) : releases.length === 0 ? (
            <p className="text-sm text-muted">{t.noReleases}</p>
          ) : (
            <>
              <Select
                aria-label={t.release}
                selectedKey={tag}
                onSelectionChange={(key) => setTag(key == null ? null : String(key))}
                className="flex min-w-72 flex-col gap-1"
              >
                <Label className="text-xs text-muted">{t.release}</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover className="max-h-80">
                  <ListBox>
                    {releases.map((r) => (
                      <ListBox.Item key={r.tag} id={r.tag} textValue={r.tag} isDisabled={r.installed}>
                        <span className="flex w-full items-center justify-between gap-3">
                          <span>
                            {r.version}
                            {r.prerelease ? ` · ${t.prerelease}` : ""}
                            {r.installed ? ` · ${t.installed}` : ""}
                          </span>
                          <span className="text-xs text-muted">{r.published_at?.slice(0, 10)}</span>
                        </span>
                        <ListBox.ItemIndicator />
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>
              <Button
                size="sm"
                variant="primary"
                isDisabled={!tag}
                onPress={() =>
                  tag &&
                  act(
                    call("slicers", {
                      method: "POST",
                      headers: { "content-type": "application/json" },
                      body: JSON.stringify({ family: family.key, tag }),
                    }),
                  ).then(() => setReleases(null))
                }
              >
                <LuDownload aria-hidden /> {t.installThis}
              </Button>
              {chosen && (
                <p className="w-full text-xs text-muted">
                  {chosen.asset_name} · {formatBytes(chosen.size)}
                  {chosen.sha256 ? ` · sha256 ${chosen.sha256.slice(0, 12)}…` : ` · ${t.noChecksum}`}
                </p>
              )}
            </>
          )}
          {error && <p className="w-full text-sm text-danger">{error}</p>}
        </div>
      </Card.Content>
    </Card>
  );
}

function VersionRow({ v, act }: { v: SlicerVersion; act: (p: Promise<unknown>) => Promise<void> }) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.slicers;
  const working = v.status === "installing" || v.status === "testing";
  const result = v.test_result;
  return (
    <li className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
      <span className="min-w-24 font-medium tabular-nums">{v.version}</span>
      <Chip
        size="sm"
        variant="soft"
        color={v.status === "active" ? "success" : v.status === "failed" ? "danger" : "default"}
      >
        {working && <Spinner size="sm" />}
        {t.status[v.status]}
        {working && v.stage ? ` · ${v.stage}` : ""}
      </Chip>
      <span className="min-w-0 flex-1 text-xs text-muted">
        {v.error ? (
          <span className="text-danger">{v.error}</span>
        ) : result ? (
          result.ok ? (
            t.tested
              .replace("{s}", String(result.seconds ?? "?"))
              .replace("{g}", result.grams != null ? result.grams.toFixed(2) : "?")
              .replace("{at}", formatDateTime(result.at, { locale, timeZone }))
          ) : (
            <span className="text-danger">{result.error}</span>
          )
        ) : null}
        {v.sha256 && <span className="block">sha256 {v.sha256.slice(0, 16)}…</span>}
      </span>
      <span className="flex gap-1">
        {v.status === "installed" && (
          <Button size="sm" variant="secondary" onPress={() => act(call(`slicers/${v.id}/activate`, { method: "POST" }))}>
            <LuCheck aria-hidden /> {t.activate}
          </Button>
        )}
        {(v.status === "installed" || v.status === "active") && (
          <Button size="sm" variant="ghost" onPress={() => act(call(`slicers/${v.id}/test`, { method: "POST" }))}>
            <LuPlay aria-hidden /> {t.test}
          </Button>
        )}
        {(v.status === "installed" || v.status === "failed") && (
          <Button
            size="sm"
            variant="ghost"
            onPress={() => {
              if (window.confirm(t.confirmRemove.replace("{v}", v.version))) {
                void act(call(`slicers/${v.id}`, { method: "DELETE" }));
              }
            }}
          >
            <LuTrash2 aria-hidden /> {t.remove}
          </Button>
        )}
      </span>
    </li>
  );
}
