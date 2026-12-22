"use client";

import { type KeyboardEvent, useState } from "react";
import { LuPencil } from "react-icons/lu";

import { useI18n } from "@/i18n/provider";

/**
 * A name of one's own for something in a list: shown when it has one,
 * offered when it does not, and typed in place.
 *
 * Enter or leaving the field keeps it, Escape does not, and an empty one
 * takes the name away. ``url`` takes a PATCH and answers with the whole thing.
 */
export function EditName<T>({
  name,
  url,
  onSaved,
  className = "",
}: {
  name: string | null;
  url: string;
  onSaved: (item: T) => void;
  className?: string;
}) {
  const { dict } = useI18n();
  const t = dict.names;
  const [text, setText] = useState<string | null>(null); // null while not editing
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    if (text === null || busy) return;
    if (text.trim() === (name ?? "")) {
      setText(null);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const r = await fetch(url, {
        method: "PATCH",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: text }),
      });
      const reply = await r.json().catch(() => null);
      if (!r.ok) throw new Error(reply?.error?.message ?? `HTTP ${r.status}`);
      onSaved(reply as T);
      setText(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (text === null) {
    return (
      <button
        type="button"
        onClick={() => setText(name ?? "")}
        title={name ? t.change : t.add}
        aria-label={name ? `${t.change}: ${name}` : t.add}
        className={`flex min-w-0 max-w-full items-center gap-1.5 text-left hover:text-foreground ${
          name ? "font-semibold" : "text-xs text-muted"
        } ${className}`}
      >
        <span className="truncate">{name ?? t.add}</span>
        <LuPencil className="size-3 shrink-0 text-muted" aria-hidden />
      </button>
    );
  }
  return (
    <span className={`flex min-w-0 flex-col gap-1 ${className}`}>
      <input
        autoFocus
        value={text}
        maxLength={120}
        disabled={busy}
        aria-label={t.label}
        placeholder={t.hint}
        onChange={(e) => setText(e.target.value)}
        onBlur={save}
        onKeyDown={(e: KeyboardEvent) => {
          if (e.key === "Enter") {
            e.preventDefault();
            save();
          } else if (e.key === "Escape") setText(null);
        }}
        className="w-full min-w-0 rounded-lg border border-separator bg-transparent px-2 py-1 text-sm outline-none focus:border-accent"
      />
      {error && <span className="text-xs text-danger">{error}</span>}
    </span>
  );
}
