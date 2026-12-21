"use client";

import { Button, Card, SearchField } from "@heroui/react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { LuPackage, LuPlus } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";
import type { Supply } from "@/lib/types";
import { supplyPhotoUrl, supplyUrl } from "@/lib/urls";

import { money } from "./format";
import { SupplyDialog } from "./supply-dialog";

/** The Supplies tab: grouped by category, each with its derived price. */
export function SuppliesBrowser({
  catalogId,
  slug,
  currency,
  supplies,
}: {
  catalogId: string;
  slug: string;
  currency: string;
  supplies: Supply[];
}) {
  const { dict } = useI18n();
  const t = dict.inventory.supplies;
  const [adding, setAdding] = useState(false);
  const [query, setQuery] = useState("");
  const categories = [...new Set(supplies.map((s) => s.category).filter((c): c is string => Boolean(c)))];

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const shown = supplies.filter(
      (s) => !q || [s.name, s.key, s.category, s.description].some((v) => v?.toLowerCase().includes(q)),
    );
    const out = new Map<string, Supply[]>();
    for (const s of shown) {
      const name = s.category ?? "";
      out.set(name, [...(out.get(name) ?? []), s]);
    }
    return [...out.entries()];
  }, [supplies, query]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SearchField aria-label={t.search} value={query} onChange={setQuery} className="w-full max-w-xs">
          <SearchField.Group>
            <SearchField.SearchIcon />
            <SearchField.Input placeholder={t.search} />
            <SearchField.ClearButton />
          </SearchField.Group>
        </SearchField>
        <Button onPress={() => setAdding(true)}>
          <LuPlus className="size-4" aria-hidden />
          {t.add}
        </Button>
      </div>
      <p className="text-sm text-muted">{t.intro}</p>
      {supplies.length === 0 && (
        <Card>
          <Card.Content className="py-10 text-center text-sm text-muted">{t.empty}</Card.Content>
        </Card>
      )}
      {groups.map(([category, rows]) => (
        <section key={category} className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold text-muted">{category || t.uncategorized}</h3>
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {rows.map((s) => (
              <li key={s.id}>
                <Link
                  href={supplyUrl(slug, s.key)}
                  className="flex items-center gap-3 rounded-xl border border-separator bg-surface p-3 hover:border-accent"
                >
                  <div className="flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-default">
                    {s.photo_hash ? (
                      // eslint-disable-next-line @next/next/no-img-element -- relayed, session-bound
                      <img src={supplyPhotoUrl(catalogId, s)} alt="" className="size-full object-cover" />
                    ) : (
                      <LuPackage className="size-6 text-muted" aria-hidden />
                    )}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{s.name}</p>
                    <p className="text-sm">
                      {s.unit_price === null ? (
                        <span className="text-warning">{t.noPrice}</span>
                      ) : (
                        <>
                          {money(currency, s.unit_price)} <span className="text-muted">/ {s.unit}</span>
                        </>
                      )}
                    </p>
                    <p className="truncate text-xs text-muted">
                      {s.purchases.length === 1
                        ? t.purchaseOne
                        : t.purchaseCount.replace("{count}", String(s.purchases.length))}
                    </p>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {adding && (
        <SupplyDialog
          catalogId={catalogId}
          slug={slug}
          supply={null}
          categories={categories}
          isOpen
          onClose={() => setAdding(false)}
        />
      )}
    </div>
  );
}
