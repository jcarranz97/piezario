"use client";

import {
  Button,
  Checkbox,
  ListBox,
  SearchField,
  Select,
  ToggleButton,
  ToggleButtonGroup,
  Tooltip,
} from "@heroui/react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, useTransition } from "react";

import { useI18n } from "@/i18n/provider";
import type { Facet } from "@/lib/types";

const ALL = "__all__";

/**
 * Search and filters for the grid. All state lives in the URL, so a
 * filtered view can be linked and survives a refresh; the server page
 * reads it and asks the backend.
 */
export function ProjectFilters({
  categories,
  tags,
  capabilities,
  places,
  archivedCount,
  unreleasedCount,
}: {
  categories: Facet[];
  tags: Facet[];
  capabilities: Facet[];
  places: Facet[];
  archivedCount: number;
  unreleasedCount: number;
}) {
  const { dict } = useI18n();
  const t = dict.projects;
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const [, startTransition] = useTransition();
  const [search, setSearch] = useState(params.get("q") ?? "");

  const update = (changes: Record<string, string | string[] | null>) => {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      next.delete(key);
      if (Array.isArray(value)) value.forEach((v) => next.append(key, v));
      else if (value) next.set(key, value);
    }
    next.delete("page");
    const query = next.toString();
    startTransition(() => router.replace(query ? `${pathname}?${query}` : pathname));
  };

  // Search as you type, after a pause.
  useEffect(() => {
    if (search === (params.get("q") ?? "")) return;
    const timer = setTimeout(() => update({ q: search.trim() || null }), 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const selectedCaps = params.getAll("cap");
  const active = Boolean(
    params.get("q") || params.get("category") || params.get("tag") || params.get("place") || selectedCaps.length,
  );

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <SearchField
          aria-label={t.search}
          value={search}
          onChange={setSearch}
          className="min-w-64 flex-1"
        >
          <SearchField.Group>
            <SearchField.SearchIcon />
            <SearchField.Input placeholder={t.search} />
            <SearchField.ClearButton />
          </SearchField.Group>
        </SearchField>
        <Select
          aria-label={t.category}
          selectedKey={params.get("category") ?? ALL}
          onSelectionChange={(key) =>
            update({ category: key === ALL ? null : String(key) })
          }
          className="min-w-48"
        >
          <Select.Trigger>
            <Select.Value />
            <Select.Indicator />
          </Select.Trigger>
          <Select.Popover>
            <ListBox>
              <ListBox.Item id={ALL} textValue={t.allCategories}>
                {t.allCategories}
                <ListBox.ItemIndicator />
              </ListBox.Item>
              {categories.map((c) => (
                <ListBox.Item key={c.value} id={c.value} textValue={c.value}>
                  <span style={{ paddingLeft: `${(c.value.split("/").length - 1) * 12}px` }}>
                    {c.value.split("/").pop()}{" "}
                    <span className="text-muted">({c.count})</span>
                  </span>
                  <ListBox.ItemIndicator />
                </ListBox.Item>
              ))}
            </ListBox>
          </Select.Popover>
        </Select>
        {tags.length > 0 && (
          <Select
            aria-label={t.tag}
            selectedKey={params.get("tag") ?? ALL}
            onSelectionChange={(key) => update({ tag: key === ALL ? null : String(key) })}
            className="min-w-40"
          >
            <Select.Trigger>
              <Select.Value />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                <ListBox.Item id={ALL} textValue={t.allTags}>
                  {t.allTags}
                  <ListBox.ItemIndicator />
                </ListBox.Item>
                {tags.map((tag) => (
                  <ListBox.Item key={tag.value} id={tag.value} textValue={tag.value}>
                    {tag.value} <span className="text-muted">({tag.count})</span>
                    <ListBox.ItemIndicator />
                  </ListBox.Item>
                ))}
              </ListBox>
            </Select.Popover>
          </Select>
        )}
        {places.length > 0 && (
          <Select
            aria-label={dict.selling.title}
            selectedKey={params.get("place") ?? ALL}
            onSelectionChange={(key) => update({ place: key === ALL ? null : String(key) })}
            className="min-w-40"
          >
            <Select.Trigger>
              <Select.Value />
              <Select.Indicator />
            </Select.Trigger>
            <Select.Popover>
              <ListBox>
                <ListBox.Item id={ALL} textValue={dict.selling.any}>
                  {dict.selling.any}
                  <ListBox.ItemIndicator />
                </ListBox.Item>
                <ListBox.Item id="*" textValue={dict.selling.anywhere}>
                  {dict.selling.anywhere}
                  <ListBox.ItemIndicator />
                </ListBox.Item>
                {places.map((p) => (
                  <ListBox.Item key={p.value} id={p.value} textValue={p.value}>
                    {p.value} <span className="text-muted">({p.count})</span>
                    <ListBox.ItemIndicator />
                  </ListBox.Item>
                ))}
              </ListBox>
            </Select.Popover>
          </Select>
        )}
        {active && (
          <Button
            variant="ghost"
            onPress={() => {
              setSearch("");
              update({ q: null, category: null, tag: null, place: null, cap: null });
            }}
          >
            {t.clear}
          </Button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {capabilities.length > 0 && (
          <ToggleButtonGroup
            aria-label={t.capabilities}
            selectionMode="multiple"
            selectedKeys={new Set(selectedCaps)}
            onSelectionChange={(keys) => update({ cap: [...keys].map(String) })}
            size="sm"
            className="flex-wrap"
          >
            {capabilities.map((c) => (
              <Tooltip key={c.value} delay={400}>
                <ToggleButton id={c.value}>
                  {t.capabilityLabels[c.value] ?? c.value}
                  <span className="text-muted">{c.count}</span>
                </ToggleButton>
                <Tooltip.Content>{t.capabilityHints[c.value] ?? c.value}</Tooltip.Content>
              </Tooltip>
            ))}
          </ToggleButtonGroup>
        )}
        <Checkbox
          isSelected={params.get("archived") === "1"}
          onChange={(on) => update({ archived: on ? "1" : null })}
        >
          <Checkbox.Content>
            <Checkbox.Control>
              <Checkbox.Indicator />
            </Checkbox.Control>
            <span className="text-sm">
              {t.includeArchived} <span className="text-muted">{archivedCount}</span>
            </span>
          </Checkbox.Content>
        </Checkbox>
        {(unreleasedCount > 0 || params.get("unreleased") === "1") && (
          <Checkbox
            isSelected={params.get("unreleased") === "1"}
            onChange={(on) => update({ unreleased: on ? "1" : null })}
          >
            <Checkbox.Content>
              <Checkbox.Control>
                <Checkbox.Indicator />
              </Checkbox.Control>
              <span className="text-sm">
                {t.includeUnreleased} <span className="text-muted">{unreleasedCount}</span>
              </span>
            </Checkbox.Content>
          </Checkbox>
        )}
      </div>
    </div>
  );
}
