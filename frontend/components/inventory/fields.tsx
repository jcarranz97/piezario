"use client";

import { Description, Input, Label, TextArea, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { useI18n } from "@/i18n/provider";
import type { ActionState } from "@/lib/action-state";

/** One labelled text box; the inventory forms are rows of these. */
export function Field({
  label,
  value,
  onChange,
  optional = false,
  help,
  placeholder,
  numeric = false,
  type,
  multiline = false,
  className,
  list,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  optional?: boolean;
  help?: string;
  placeholder?: string;
  numeric?: boolean;
  type?: string;
  multiline?: boolean;
  className?: string;
  list?: string;
}) {
  const { dict } = useI18n();
  return (
    <TextField value={value} onChange={onChange} className={className}>
      <Label>
        {label}
        {optional && <span className="text-muted"> ({dict.common.optional})</span>}
      </Label>
      {multiline ? (
        <TextArea rows={3} placeholder={placeholder} />
      ) : (
        <Input
          placeholder={placeholder}
          inputMode={numeric ? "decimal" : undefined}
          type={type}
          list={list}
          autoComplete="off"
        />
      )}
      {help && <Description>{help}</Description>}
    </TextField>
  );
}

/** A typed number for the API: "" is null, anything else as written. */
export function amount(value: string): string | null {
  const v = value.trim().replace(",", ".");
  return v === "" ? null : v;
}

/** A nullable value as text for an input. */
export function text(value: string | number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

/**
 * Run an inventory action, keep its error for the form, and refresh the
 * page's data once it succeeds.
 */
export function useSave() {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const run = (action: () => Promise<ActionState>, after?: (state: ActionState) => void) =>
    start(async () => {
      setError(null);
      const state = await action();
      if (!state.ok) {
        setError(state.error);
        return;
      }
      after?.(state);
      router.refresh();
    });
  return { pending, error, setError, run };
}
