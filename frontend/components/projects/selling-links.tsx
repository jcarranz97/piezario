"use client";

import { Button, Card, Input, Label, TextField } from "@heroui/react";
import { type FormEvent, useState } from "react";
import { LuExternalLink, LuPlus } from "react-icons/lu";

import { ConfirmDelete } from "@/components/ui/confirm-delete";
import { useI18n } from "@/i18n/provider";
import type { Listing } from "@/lib/types";

const SHOPS = ["Etsy", "Amazon", "Facebook Marketplace", "Mercado Libre", "eBay", "Instagram", "TikTok", "Shopify"];

/** Where a project is sold: a link for each shop. */
export function SellingLinks({ projectId, listings: initial }: { projectId: string; listings: Listing[] }) {
  const { dict } = useI18n();
  const t = dict.selling;
  const [listings, setListings] = useState(initial);
  const [adding, setAdding] = useState(false);
  const [url, setUrl] = useState("");
  const [place, setPlace] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function add(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(`/api/projects/${projectId}/listings`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ url, ...(place.trim() ? { place } : {}) }),
      });
      const reply = await r.json().catch(() => null);
      if (!r.ok) {
        const code = reply?.error?.code;
        throw new Error(
          code === "LISTING_EXISTS" ? t.exists : code === "VALIDATION_ERROR" ? t.invalid : (reply?.error?.message ?? `HTTP ${r.status}`),
        );
      }
      setUrl("");
      setPlace("");
      setAdding(false);
      setListings((all) => [...all, reply as Listing].sort((a, b) => a.place.localeCompare(b.place)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <Card.Header>
        <Card.Title>{t.title}</Card.Title>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        {listings.length === 0 && !adding && <p className="text-sm text-muted">{t.empty}</p>}
        {listings.length > 0 && (
          <ul className="flex flex-col gap-1">
            {listings.map((l) => (
              <li key={l.id} className="flex items-center gap-1">
                <a
                  href={l.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={l.url}
                  className="flex min-w-0 flex-1 items-center gap-2 text-sm hover:text-accent"
                >
                  <LuExternalLink className="size-3.5 shrink-0 text-muted" aria-hidden />
                  <span className="shrink-0 font-medium">{l.place}</span>
                  <span className="truncate text-xs text-muted">{l.url.replace(/^https?:\/\/(www\.)?/, "")}</span>
                </a>
                <ConfirmDelete
                  label={`${t.remove}: ${l.place}`}
                  title={t.removeTitle.replace("{place}", l.place)}
                  urls={[`/api/listings/${l.id}`]}
                  onDeleted={() => setListings((all) => all.filter((x) => x.id !== l.id))}
                >
                  <p>{t.removeBody}</p>
                </ConfirmDelete>
              </li>
            ))}
          </ul>
        )}
        {adding ? (
          <form onSubmit={add} className="flex flex-col gap-3">
            <TextField value={url} onChange={setUrl} isRequired>
              <Label>{t.link}</Label>
              <Input autoFocus inputMode="url" placeholder="https://www.etsy.com/listing/…" maxLength={990} />
            </TextField>
            <TextField value={place} onChange={setPlace}>
              <Label>{t.place}</Label>
              <Input list="shops" placeholder={t.placeHint} maxLength={60} />
            </TextField>
            <datalist id="shops">
              {SHOPS.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
            {error && <p className="text-sm text-danger">{error}</p>}
            <div className="flex gap-2">
              <Button type="submit" size="sm" isPending={busy} isDisabled={!url.trim()}>
                {dict.common.save}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                isDisabled={busy}
                onPress={() => {
                  setAdding(false);
                  setError(null);
                }}
              >
                {dict.common.cancel}
              </Button>
            </div>
          </form>
        ) : (
          <Button size="sm" variant="secondary" className="self-start" onPress={() => setAdding(true)}>
            <LuPlus className="size-3.5" aria-hidden /> {t.add}
          </Button>
        )}
      </Card.Content>
    </Card>
  );
}
