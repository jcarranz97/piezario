"use client";

import { Button, Card, Chip } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { LuDownload, LuExternalLink, LuImageUp, LuPackage, LuPencil, LuPlus, LuTrash2 } from "react-icons/lu";

import { deletePurchaseAction, deleteSupplyAction, removeSupplyPhotoAction } from "@/actions/inventory.action";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import type { Purchase, Supply } from "@/lib/types";
import { supplyPhotoUrl } from "@/lib/urls";

import { useSave } from "./fields";
import { money, quantity } from "./format";
import { PurchaseDialog } from "./purchase-dialog";
import { SupplyDialog } from "./supply-dialog";

const MAX_PHOTO_PX = 800;

/** Downscale in the browser so the server's 2 MB cap is a backstop (FR-123). */
async function shrink(file: File): Promise<Blob> {
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_PHOTO_PX / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/webp", 0.85));
    return blob ?? file;
  } catch {
    return file;
  }
}

/** One supply: photo, derived price, and the purchases it comes from. */
export function SupplyDetail({
  catalogId,
  slug,
  currency,
  supply,
  categories,
}: {
  catalogId: string;
  slug: string;
  currency: string;
  supply: Supply;
  categories: string[];
}) {
  const { dict } = useI18n();
  const t = dict.inventory.supplies;
  const tp = dict.inventory.purchases;
  const router = useRouter();
  const { pending, error, setError, run } = useSave();
  const [editing, setEditing] = useState(false);
  const [purchase, setPurchase] = useState<Purchase | "new" | null>(null);
  const [uploading, setUploading] = useState(false);
  const picker = useRef<HTMLInputElement>(null);

  async function upload(file: File) {
    setUploading(true);
    setError(null);
    try {
      const res = await fetch(`/api/catalogs/${catalogId}/supplies/${encodeURIComponent(supply.key)}/photo`, {
        method: "PUT",
        body: await shrink(file),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        const code = body?.error?.code as string | undefined;
        setError((code && dict.errors.codes[code]) || body?.error?.message || dict.errors.generic);
      }
      router.refresh();
    } catch {
      setError(dict.errors.unreachable);
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <FormAlert error={error} />
      <Card>
        <Card.Content className="flex flex-col gap-5 sm:flex-row">
          <div className="flex shrink-0 flex-col items-center gap-2">
            <div className="flex size-40 items-center justify-center overflow-hidden rounded-xl bg-default">
              {supply.photo_hash ? (
                // eslint-disable-next-line @next/next/no-img-element -- relayed, session-bound
                <img src={supplyPhotoUrl(catalogId, supply)} alt={supply.name} className="size-full object-cover" />
              ) : (
                <LuPackage className="size-10 text-muted" aria-hidden />
              )}
            </div>
            <input
              ref={picker}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              className="hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) void upload(file);
              }}
            />
            <div className="flex gap-1">
              <Button size="sm" variant="tertiary" isDisabled={uploading} onPress={() => picker.current?.click()}>
                <LuImageUp className="size-4" aria-hidden />
                {supply.photo_hash ? t.replacePhoto : t.addPhoto}
              </Button>
              {supply.photo_filename && (
                <a
                  href={supplyPhotoUrl(catalogId, supply)}
                  download={supply.photo_filename}
                  aria-label={t.downloadPhoto}
                  title={t.downloadPhoto}
                  className="inline-flex size-8 items-center justify-center rounded-lg text-muted hover:bg-default hover:text-foreground"
                >
                  <LuDownload className="size-4" aria-hidden />
                </a>
              )}
              {supply.photo_hash && (
                <Button
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  aria-label={t.removePhoto}
                  isDisabled={pending}
                  onPress={() => run(() => removeSupplyPhotoAction(catalogId, slug, supply.key))}
                >
                  <LuTrash2 className="size-4" aria-hidden />
                </Button>
              )}
            </div>
          </div>
          <div className="flex min-w-0 flex-1 flex-col gap-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-mono text-xs text-muted">{supply.key}</p>
                {supply.category && (
                  <Chip size="sm" variant="tertiary" className="mt-1">
                    {supply.category}
                  </Chip>
                )}
              </div>
              <div className="flex gap-2">
                <Button size="sm" variant="secondary" onPress={() => setEditing(true)}>
                  <LuPencil className="size-4" aria-hidden />
                  {t.edit}
                </Button>
                <Button
                  size="sm"
                  variant="danger-soft"
                  isDisabled={pending}
                  onPress={() => {
                    if (!window.confirm(t.deleteConfirm.replace("{name}", supply.name))) return;
                    run(
                      () => deleteSupplyAction(catalogId, slug, supply.key),
                      () => router.push(`/${slug}/supplies`),
                    );
                  }}
                >
                  {dict.common.delete}
                </Button>
              </div>
            </div>
            <p className="text-2xl font-semibold">
              {supply.unit_price === null ? (
                <span className="text-base font-normal text-warning">{t.noPrice}</span>
              ) : (
                <>
                  {money(currency, supply.unit_price)}{" "}
                  <span className="text-base font-normal text-muted">/ {supply.unit}</span>
                </>
              )}
            </p>
            <p className="text-xs text-muted">{t.priceHelp}</p>
            {supply.description && <p className="whitespace-pre-line text-sm">{supply.description}</p>}
          </div>
        </Card.Content>
      </Card>

      <Card>
        <Card.Header className="flex flex-row items-center justify-between">
          <Card.Title>{tp.title}</Card.Title>
          <Button size="sm" onPress={() => setPurchase("new")}>
            <LuPlus className="size-4" aria-hidden />
            {tp.add}
          </Button>
        </Card.Header>
        <Card.Content>
          {supply.purchases.length === 0 ? (
            <p className="py-4 text-center text-sm text-muted">{tp.empty}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted">
                  <tr>
                    <th className="py-2 pr-3 font-medium">{tp.date}</th>
                    <th className="py-2 pr-3 text-right font-medium">{tp.packagePrice}</th>
                    <th className="py-2 pr-3 text-right font-medium">{tp.packageQty}</th>
                    <th className="py-2 pr-3 text-right font-medium">{tp.each}</th>
                    <th className="py-2 pr-3 font-medium">{tp.notes}</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {supply.purchases.map((p) => {
                    const each =
                      p.package_price !== null && p.package_quantity !== null
                        ? Number(p.package_price) / Number(p.package_quantity)
                        : null;
                    return (
                      <tr
                        key={p.id}
                        className={`border-t border-separator ${p.counts_toward_price ? "" : "text-muted"}`}
                      >
                        <td className="py-2 pr-3 whitespace-nowrap">
                          {p.purchased_on ?? tp.undated}
                          {!p.counts_toward_price && (
                            <Chip size="sm" variant="soft" className="ml-2">
                              {tp.notCounted}
                            </Chip>
                          )}
                        </td>
                        <td className="py-2 pr-3 text-right">{money(currency, p.package_price)}</td>
                        <td className="py-2 pr-3 text-right">{quantity(p.package_quantity)}</td>
                        <td className="py-2 pr-3 text-right">{money(currency, each)}</td>
                        <td className="max-w-64 py-2 pr-3">
                          {p.url && (
                            <a
                              href={p.url}
                              target="_blank"
                              rel="noopener noreferrer nofollow"
                              className="mr-2 inline-flex items-center gap-1 text-accent hover:underline"
                            >
                              {tp.link}
                              <LuExternalLink className="size-3" aria-hidden />
                            </a>
                          )}
                          <span className="text-xs">{p.notes}</span>
                        </td>
                        <td className="py-2 whitespace-nowrap text-right">
                          <Button
                            isIconOnly
                            size="sm"
                            variant="ghost"
                            aria-label={tp.edit}
                            onPress={() => setPurchase(p)}
                          >
                            <LuPencil className="size-4" aria-hidden />
                          </Button>
                          <Button
                            isIconOnly
                            size="sm"
                            variant="ghost"
                            aria-label={dict.common.delete}
                            isDisabled={pending}
                            onPress={() => {
                              if (!window.confirm(tp.deleteConfirm)) return;
                              run(() => deletePurchaseAction(slug, p.id));
                            }}
                          >
                            <LuTrash2 className="size-4" aria-hidden />
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card.Content>
      </Card>

      {editing && (
        <SupplyDialog
          catalogId={catalogId}
          slug={slug}
          supply={supply}
          categories={categories}
          isOpen
          onClose={() => setEditing(false)}
        />
      )}
      {purchase && (
        <PurchaseDialog
          key={purchase === "new" ? "new" : purchase.id}
          catalogId={catalogId}
          slug={slug}
          supplyKey={supply.key}
          purchase={purchase === "new" ? null : purchase}
          onClose={() => setPurchase(null)}
        />
      )}
    </div>
  );
}
