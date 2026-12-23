"use client";

import { Button, Card, Chip, ListBox, Select } from "@heroui/react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useRef, useState, useTransition } from "react";
import { LuChevronDown, LuChevronRight } from "react-icons/lu";

import { type PricingBody, type PricingConfirm, setPricingAction } from "@/actions/costing.action";
import { money, quantity } from "@/components/inventory/format";
import { FormAlert } from "@/components/ui/form-alert";
import { useI18n } from "@/i18n/provider";
import { useShowChange } from "@/lib/use-change";
import type { CostCard as Card_, CostGroup, CostLine } from "@/lib/types";
import { fileUrl, labUrl, projectUrl } from "@/lib/urls";

const BY_TABLE = "__table__";

/** Run a pricing action, keep its error, and hand the repriced card on. */
function usePricing(onCard: (card: Card_ | null) => void) {
  const show = useShowChange();
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<PricingConfirm | null>(null);
  const run = (body: PricingBody, projectId: string) =>
    start(async () => {
      setError(null);
      setConfirm(null);
      const state = await setPricingAction(projectId, body);
      if (state.confirm) setConfirm(state.confirm);
      else if (!state.ok) setError(state.error);
      else if (state.card !== undefined) {
        onCard(state.card);
        // A price is a change like any other: go and see it.
        if (state.card?.change) show(state.card.change);
      }
    });
  return { pending, error, confirm, setConfirm, run };
}

/**
 * The filament picked on the card, if one was. Undefined leaves each slot
 * its own; sending the one the card shows would price every slot with it.
 */
function useAskedFilament(): string | undefined {
  return useSearchParams().get("filament") ?? undefined;
}

function pct(value: string | null): string {
  if (value === null) return "—";
  const n = Number(value);
  return `${Number.isFinite(n) ? Number(n.toFixed(2)) : value}%`;
}

function minutes(seconds: string | null): string {
  if (seconds === null) return "—";
  const m = Number(seconds) / 60;
  return m >= 60 ? `${Math.floor(m / 60)} h ${Math.round(m % 60)} min` : `${Number(m.toFixed(1))} min`;
}

/** One line of the card; with children it expands to its breakdown (FR-143). */
function Row({
  label,
  value,
  strong = false,
  muted = false,
  children,
}: {
  label: ReactNode;
  value: ReactNode;
  strong?: boolean;
  muted?: boolean;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const head = (
    <>
      <span className="flex items-center gap-1">
        {children ? (
          open ? (
            <LuChevronDown className="size-3.5" aria-hidden />
          ) : (
            <LuChevronRight className="size-3.5" aria-hidden />
          )
        ) : (
          <span className="w-3.5" aria-hidden />
        )}
        {label}
      </span>
      <span className="ml-auto tabular-nums">{value}</span>
    </>
  );
  const cls = `flex w-full items-center gap-2 py-0.5 text-left ${strong ? "font-semibold" : ""} ${muted ? "text-muted" : ""}`;
  return (
    <div>
      {children ? (
        <button
          type="button"
          className={`${cls} hover:text-accent`}
          onClick={() => setOpen(!open)}
          aria-expanded={open}
        >
          {head}
        </button>
      ) : (
        <div className={cls}>{head}</div>
      )}
      {children && open && (
        <div className="mb-1 ml-5 border-l border-separator pl-3 text-xs text-muted">{children}</div>
      )}
    </div>
  );
}

/**
 * One breakdown line, always on one line: the name truncates (its full
 * text on hover), the measure and the amount never wrap.
 */
function Detail({
  name,
  title,
  meta,
  amount,
  indent = false,
}: {
  name: ReactNode;
  title?: string;
  meta?: ReactNode;
  amount: ReactNode;
  indent?: boolean;
}) {
  return (
    <div className="flex items-baseline gap-2 py-0.5 whitespace-nowrap">
      <span className={`min-w-0 flex-1 truncate ${indent ? "pl-3" : ""}`} title={title}>
        {name}
      </span>
      {meta !== undefined && <span className="shrink-0 tabular-nums">{meta}</span>}
      <span className="w-16 shrink-0 text-right tabular-nums">{amount}</span>
    </div>
  );
}

/** How a rate is built, one short labelled line per part. */
function Facts({ items, note }: { items: [string, ReactNode][]; note?: string }) {
  return (
    <div className="pb-1">
      <dl className="grid grid-cols-[1fr_auto] gap-x-3">
        {items.map(([label, value]) => (
          <div key={label} className="contents">
            <dt>{label}</dt>
            <dd className="text-right whitespace-nowrap tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {note && <p className="pt-0.5 italic">{note}</p>}
    </div>
  );
}

/** "out/Pencil_PLA_5h45m.gcode.3mf" to "Pencil_PLA_5h45m". */
function shortName(relPath: string): string {
  return relPath
    .split("/")
    .pop()!
    .replace(/(\.gcode)?\.3mf$/i, "");
}

function grams(value: string | null): string {
  return value === null ? "—" : `${Number(Number(value).toFixed(1))} g`;
}

/**
 * The per-kg rate a file was priced at; null when several filaments each
 * have their own, listed below it. A file with no breakdown was priced at
 * the chosen filament's rate, or else the catalog's default.
 */
function fileRate(card: Card_, f: CostGroup["files"][number]): string | null {
  if (f.filament === null || f.materials.length > 1) return null;
  if (f.materials.length === 1) return f.materials[0].rate;
  const chosen = card.filament_options.find((o) => o.key === card.filament_key);
  return chosen?.price_per_kg ?? card.rates.filament_per_kg;
}

function Lines({ lines, currency }: { lines: CostLine[]; currency: string }) {
  const { dict } = useI18n();
  return (
    <>
      {lines.map((ln) => (
        <Detail
          key={`${ln.kind}-${ln.key}`}
          title={ln.name ?? ln.key}
          name={
            <>
              {quantity(ln.quantity)} × {ln.name ?? ln.key}
              {ln.name === null && <span className="text-warning"> · {dict.costing.notInInventory}</span>}
              {ln.name !== null && ln.unit_price === null && (
                <span className="text-warning"> · {dict.costing.noPrice}</span>
              )}
            </>
          }
          meta={ln.unit_price !== null ? `@ ${money(currency, ln.unit_price)}` : undefined}
          amount={money(currency, ln.line_total)}
        />
      ))}
    </>
  );
}

/** The Price line: click to type a target price; the markup is back-solved (FR-142). */
function PriceRow({
  group,
  currency,
  projectId,
  onCard,
}: {
  group: CostGroup;
  currency: string;
  projectId: string;
  onCard: (card: Card_ | null) => void;
}) {
  const { dict } = useI18n();
  const t = dict.costing;
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const { pending, error, confirm, setConfirm, run } = usePricing(onCard);
  const filamentKey = useAskedFilament();
  // A kit's price moves its discount even when it adds no cost itself.
  const isKit = group.rows.components !== null;
  const adjustable = Number(isKit ? group.landed : group.own_landed) > 0;

  // Enter commits, and the input's blur as it unmounts must not commit
  // again: both run in the same render, so state cannot tell them apart.
  const open = useRef(false);
  const commit = () => {
    if (!open.current) return;
    open.current = false;
    setEditing(false);
    const target = value.trim().replace(",", ".");
    if (!target || !(Number(target) > 0)) return;
    run({ target_price: target, group: group.name, filament_key: filamentKey }, projectId);
  };

  return (
    <div>
      <div className="flex items-center gap-2 py-0.5 text-base font-semibold">
        <span className="w-3.5" aria-hidden />
        {t.price}
        <span className="ml-auto">
          {editing ? (
            <span className="flex items-center gap-1">
              <span className="text-muted">{currency}</span>
              <input
                type="text"
                inputMode="decimal"
                autoFocus
                aria-label={t.targetPrice}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                onBlur={commit}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commit();
                  if (e.key === "Escape") {
                    open.current = false;
                    setEditing(false);
                  }
                }}
                className="w-24 rounded border border-separator bg-transparent px-1 text-right tabular-nums"
              />
            </span>
          ) : adjustable ? (
            <button
              type="button"
              disabled={pending}
              title={t.targetHelp}
              className="tabular-nums underline decoration-dotted underline-offset-4 hover:text-accent"
              onClick={() => {
                setValue(Number(group.price).toFixed(2));
                open.current = true;
                setEditing(true);
              }}
            >
              {money(currency, group.price)}
            </button>
          ) : (
            <span className="tabular-nums">{money(currency, group.price)}</span>
          )}
        </span>
      </div>
      {confirm && (
        <div className="mt-1 flex flex-col gap-2 rounded-lg border border-warning p-2 text-xs">
          <p>
            {t.confirmAbove
              .replace("{price}", money(currency, confirm.price))
              .replace("{extra}", money(currency, confirm.extra_profit))
              .replace("{markup}", pct(confirm.markup_percent))}
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              isDisabled={pending}
              onPress={() =>
                run(
                  { target_price: confirm.price, group: group.name, filament_key: filamentKey, confirm: true },
                  projectId,
                )
              }
            >
              {t.confirm}
            </Button>
            <Button size="sm" variant="ghost" onPress={() => setConfirm(null)}>
              {t.cancel}
            </Button>
          </div>
        </div>
      )}
      <FormAlert error={error} />
    </div>
  );
}

/** A kit's component lines, each priced at its own settings (FR-095). */
function ComponentLines({ card, slug }: { card: Card_; slug: string }) {
  const { dict } = useI18n();
  const t = dict.costing;
  const c = card.currency;
  return (
    <>
      {card.components.map((ln) => (
        <div key={ln.reference} className="py-0.5">
          <div className="flex items-center gap-2 whitespace-nowrap">
            {ln.cover_file_id ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={fileUrl(ln.cover_file_id)} alt="" className="size-6 shrink-0 rounded object-cover" />
            ) : (
              <span className="size-6 shrink-0 rounded bg-default" aria-hidden />
            )}
            <span className="min-w-0 flex-1 truncate" title={ln.path ?? ln.reference}>
              {ln.quantity} ×{" "}
              {ln.project_id && ln.path ? (
                <Link href={projectUrl(slug, ln.path)} className="hover:text-accent">
                  {ln.title}
                </Link>
              ) : (
                ln.reference
              )}
            </span>
            {ln.issue === null && <span className="shrink-0 tabular-nums">@ {money(c, ln.unit_cost)}</span>}
            <span className="w-16 shrink-0 text-right tabular-nums">{money(c, ln.line_cost)}</span>
          </div>
          <p className="truncate pl-8">
            {ln.include.length
              ? t.brings.replace("{parts}", ln.include.map((p) => t.parts[p as keyof typeof t.parts] ?? p).join(", "))
              : t.printOnly}
          </p>
          {ln.issue && (
            <p className="truncate pl-8 text-warning" title={t.issues[ln.issue as keyof typeof t.issues] ?? ln.issue}>
              {t.issues[ln.issue as keyof typeof t.issues] ?? ln.issue}
            </p>
          )}
        </div>
      ))}
    </>
  );
}

function GroupRows({
  card,
  group,
  projectId,
  slug,
  onCard,
}: {
  card: Card_;
  group: CostGroup;
  projectId: string;
  slug: string;
  onCard: (card: Card_ | null) => void;
}) {
  const { dict } = useI18n();
  const t = dict.costing;
  const c = card.currency;
  const r = group.rows;
  const rates = card.rates;
  const units = rates.yield_units;
  const perUnit = units > 1 ? ` ${t.perUnit.replace("{n}", String(units))}` : "";
  const supplies = card.lines.filter((l) => l.kind === "supply");
  const packaging = card.lines.filter((l) => l.kind === "packaging");

  return (
    <div className="flex flex-col text-sm">
      {r.components !== null && (
        <Row label={t.rows.components} value={money(c, r.components)}>
          <ComponentLines card={card} slug={slug} />
        </Row>
      )}
      {r.filament !== null && (
        <Row label={t.rows.filament} value={money(c, r.filament)}>
          <Facts
            items={[
              [
                t.riskLabel.replace(
                  "{level}",
                  (t.risk as Record<string, string>)[rates.risk_level] ?? rates.risk_level,
                ),
                `× ${Number(rates.risk_factor)}`,
              ],
            ]}
            note={perUnit.trim() || undefined}
          />
          {group.files.map((f) => {
            const rate = fileRate(card, f);
            return (
              <div key={f.file_id}>
                <Detail
                  name={shortName(f.rel_path)}
                  title={f.rel_path}
                  meta={rate === null ? grams(f.grams) : `${grams(f.grams)} @ ${money(c, rate)}/kg`}
                  amount={money(c, f.filament)}
                />
                {f.materials.length > 1 &&
                  f.materials.map((m, i) => (
                    <Detail
                      key={i}
                      indent
                      name={
                        <span className="inline-flex items-center gap-1.5">
                          <span
                            className="inline-block size-3 shrink-0 rounded-full border border-separator"
                            style={{ backgroundColor: m.color ?? "transparent" }}
                            aria-hidden
                          />
                          {`${m.type ?? "?"} @ ${money(c, m.rate)}/kg`}
                        </span>
                      }
                      meta={grams(m.grams)}
                      amount={money(c, m.cost)}
                    />
                  ))}
              </div>
            );
          })}
        </Row>
      )}
      {r.machine !== null && (
        <Row label={t.rows.machine} value={money(c, r.machine)}>
          {rates.machine && (
            <Facts
              items={[
                [t.depreciation, `${money(c, rates.machine.depreciation)}/h`],
                [t.electricity, `${money(c, rates.machine.electricity)}/h`],
                [t.riskFactor, `× ${Number(rates.machine.risk)}`],
                [t.machineRate, `${money(c, rates.machine.per_hour)}/h`],
              ]}
              note={perUnit.trim() || undefined}
            />
          )}
          {group.files.map((f) => (
            <Detail
              key={f.file_id}
              name={shortName(f.rel_path)}
              title={f.rel_path}
              meta={minutes(f.seconds)}
              amount={money(c, f.machine)}
            />
          ))}
        </Row>
      )}
      {r.supplies !== null && (
        <Row label={t.rows.supplies} value={money(c, r.supplies)}>
          <Lines lines={supplies} currency={c} />
        </Row>
      )}
      {r.packaging !== null && (
        <Row label={t.rows.packaging} value={money(c, r.packaging)}>
          <Lines lines={packaging} currency={c} />
        </Row>
      )}
      {r.shipping !== null && <Row label={t.rows.shipping} value={money(c, r.shipping)} />}
      {r.labor !== null && (
        <Row label={t.rows.labor} value={money(c, r.labor)}>
          <Facts
            items={[
              [t.laborTime, `${quantity(rates.labor_minutes)} min`],
              [t.laborRate, `${money(c, rates.labor_per_hour)}/h`],
            ]}
            note={rates.labor_basis === "plate" && units > 1 ? t.laborPlate.replace("{n}", String(units)) : undefined}
          />
        </Row>
      )}
      <div className="my-1 border-t border-separator" />
      <Row label={t.landed} value={money(c, group.landed)} strong />
      {group.profit !== null && (
        <Row
          label={
            <>
              {t.profit}
              {group.markup_percent !== null && <span className="text-muted"> ({pct(group.markup_percent)})</span>}
            </>
          }
          value={money(c, group.profit)}
        >
          {r.components !== null ? (
            <Facts
              items={[
                [
                  t.ownProfit.replace("{pct}", pct(group.markup_percent)),
                  money(c, Number(group.profit) + Number(group.discount) - Number(group.components_profit)),
                ],
                [t.componentsProfit, money(c, group.components_profit)],
                ...(Number(group.discount) !== 0
                  ? ([[t.discount, `−${money(c, group.discount)}`]] as [string, string][])
                  : []),
              ]}
            />
          ) : undefined}
        </Row>
      )}
      {Number(group.discount) !== 0 && (
        <Row
          label={
            <>
              {t.discount} <span className="text-muted">({pct(group.discount_percent)})</span>
            </>
          }
          value={`−${money(c, group.discount)}`}
          muted
        />
      )}
      {group.tax !== null && (
        <Row
          label={
            <>
              {t.tax} <span className="text-muted">({pct(group.tax_percent)})</span>
            </>
          }
          value={money(c, group.tax)}
          muted
        />
      )}
      <div className="my-1 border-t border-separator" />
      <PriceRow
        key={group.name}
        group={group}
        currency={c}
        projectId={projectId}
        onCard={onCard}
      />
      {group.effective_markup_percent !== null &&
        group.markup_percent !== null &&
        Math.abs(Number(group.effective_markup_percent) - Number(group.markup_percent)) > 0.005 && (
          <p className="pl-5 text-xs text-muted">{t.effective.replace("{pct}", pct(group.effective_markup_percent))}</p>
        )}
    </div>
  );
}

/** Where the markup came from, and the way back to the README's. */
function PricingNote({
  card,
  projectId,
  onCard,
}: {
  card: Card_;
  projectId: string;
  onCard: (card: Card_ | null) => void;
}) {
  const { dict } = useI18n();
  const t = dict.costing;
  const { pending, error, run } = usePricing(onCard);
  const filamentKey = useAskedFilament();
  const p = card.pricing;
  if (p.markup !== "web" && p.discount !== "web") {
    return <p className="text-xs text-muted">{t.source[p.markup]}</p>;
  }
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-separator p-2 text-xs">
      <p>
        {t.webPricing
          .replace("{markup}", pct(p.readme_markup_percent))
          .replace("{discount}", pct(p.readme_discount_percent))}
      </p>
      <Button
        size="sm"
        variant="secondary"
        className="self-start"
        isDisabled={pending}
        onPress={() => run({ reset: true, filament_key: filamentKey }, projectId)}
      >
        {t.useReadme}
      </Button>
      <FormAlert error={error} />
    </div>
  );
}

/** Says the price is a guess from the Lab, and settles it (FR-322). */
function UnsavedNote({
  slice,
  slug,
  onSaved,
}: {
  slice: NonNullable<Card_["unsaved"]>;
  slug: string;
  /** With the change that saving made. */
  onSaved: (change: number | null | undefined) => void;
}) {
  const { dict } = useI18n();
  const t = dict.costing.unsaved;
  const [pending, setPending] = useState(false);
  const [exists, setExists] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(replace: boolean) {
    setPending(true);
    setError(null);
    try {
      const r = await fetch(`/api/slicing/slices/${slice.slice_id}/save`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ replace }),
      });
      const reply = await r.json().catch(() => null);
      if (reply?.error?.code === "SLICE_SAVE_EXISTS") setExists(true);
      else if (!r.ok) setError(reply?.error?.message ?? `HTTP ${r.status}`);
      else onSaved(reply?.saved_change);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-lg bg-warning/10 p-3 text-xs">
      <p className="font-medium">{t.title}</p>
      <p>
        {t.body}{" "}
        {slice.file_id ? (
          <Link
            href={labUrl(slug, slice.file_kind, slice.file_id, { id: slice.slice_id })}
            className="font-medium text-accent hover:underline"
          >
            {slice.name}
          </Link>
        ) : (
          <span className="font-medium">{slice.name}</span>
        )}
        . {exists ? dict.lab.past.saveExists : t.help}
      </p>
      <Button size="sm" variant="secondary" className="self-start" isPending={pending} onPress={() => save(exists)}>
        {exists ? dict.lab.past.saveReplace : t.save}
      </Button>
      <FormAlert error={error} />
    </div>
  );
}

/** The project's cost card (FR-132 to FR-144). */
export function CostCard({ card: fromPage, projectId, slug }: { card: Card_; projectId: string; slug: string }) {
  // The page's card, until a price set here answers with a newer one.
  const [card, setCard] = useState<Card_ | null>(fromPage);
  const [seen, setSeen] = useState(fromPage);
  if (fromPage !== seen) {
    setSeen(fromPage);
    setCard(fromPage);
  }
  const { dict } = useI18n();
  const t = dict.costing;
  const router = useRouter();
  const show = useShowChange();
  const pathname = usePathname();
  const params = useSearchParams();
  const [, start] = useTransition();
  const [groupName, setGroupName] = useState(fromPage.groups[0]?.name ?? "");

  const pickFilament = (key: string) => {
    const next = new URLSearchParams(params.toString());
    // "-" names no filament, so the card prices by the rate table.
    next.set("filament", key === BY_TABLE ? "-" : key);
    start(() => router.replace(`${pathname}?${next.toString()}`, { scroll: false }));
  };

  if (!card) return null; // repriced to nothing (FR-144)
  const group = card.groups.find((g) => g.name === groupName) ?? card.groups[0];
  return (
    <Card>
      <Card.Header>
        <Card.Title>{t.title}</Card.Title>
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        {card.filament_options.length > 0 && (
          <Select
            aria-label={t.filament}
            selectedKey={card.filament_key ?? BY_TABLE}
            onSelectionChange={(key) => pickFilament(String(key))}
          >
            <Select.Trigger>
              <Select.Value />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                {card.filament_options.map((f) => (
                  <ListBox.Item key={f.key} id={f.key} textValue={f.name}>
                    {f.name}
                    {f.price_per_kg !== null && (
                      <span className="text-muted"> · {money(card.currency, f.price_per_kg)}/kg</span>
                    )}
                    <ListBox.ItemIndicator />
                  </ListBox.Item>
                ))}
                <ListBox.Item id={BY_TABLE} textValue={t.byTable}>
                  {t.byTable}
                  <ListBox.ItemIndicator />
                </ListBox.Item>
              </ListBox>
            </Select.Popover>
          </Select>
        )}
        {card.groups.length > 1 && (
          <div className="flex flex-wrap gap-1">
            {card.groups.map((g) => (
              <Button
                key={g.name}
                size="sm"
                variant={g.name === group.name ? "primary" : "ghost"}
                onPress={() => setGroupName(g.name)}
              >
                {g.is_estimate ? t.estimate : g.name}
              </Button>
            ))}
          </div>
        )}
        {card.unsaved && (
          <UnsavedNote
            slice={card.unsaved}
            slug={slug}
            onSaved={(change) => {
              // The same slice, so the same price; no longer a guess.
              setCard({ ...card, unsaved: null });
              show(change);
            }}
          />
        )}
        {group && <GroupRows card={card} group={group} projectId={projectId} slug={slug} onCard={setCard} />}
        {card.notes.includes("NO_SLICED_OUTPUT") && <p className="text-xs text-muted">{t.noSliced}</p>}
        {card.notes.includes("BELOW_COST") && (
          <Chip size="sm" color="danger" variant="soft">
            {t.belowCost}
          </Chip>
        )}
        {card.unresolved_supplies.length > 0 && (
          <p className="text-xs text-warning">{t.unresolved.replace("{keys}", card.unresolved_supplies.join(", "))}</p>
        )}
        <PricingNote card={card} projectId={projectId} onCard={setCard} />
      </Card.Content>
    </Card>
  );
}
