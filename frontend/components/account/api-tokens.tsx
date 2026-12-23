"use client";

import { Alert, Button, Card, Input, Label, TextField } from "@heroui/react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LuCheck, LuCopy } from "react-icons/lu";

import { ConfirmDelete } from "@/components/ui/confirm-delete";
import { useI18n } from "@/i18n/provider";
import { formatDate } from "@/lib/format";
import type { ApiToken } from "@/lib/types";
import { callVersions } from "@/lib/versions";

function Copyable({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex items-center gap-2">
      <code className="min-w-0 flex-1 break-all rounded-md bg-default px-2 py-1.5 text-xs">{text}</code>
      <Button
        size="sm"
        variant="secondary"
        isIconOnly
        aria-label={label}
        onPress={async () => {
          // Only over https or on this machine; elsewhere it is copied by hand.
          await navigator.clipboard?.writeText(text);
          setCopied(!!navigator.clipboard);
        }}
      >
        {copied ? <LuCheck className="size-4" aria-hidden /> : <LuCopy className="size-4" aria-hidden />}
      </Button>
    </div>
  );
}

/** The user's tokens for pz and the bot (FR-286). A new one is shown once. */
export function ApiTokens({ tokens }: { tokens: ApiToken[] }) {
  const { dict, locale, timeZone } = useI18n();
  const t = dict.tokens;
  const router = useRouter();
  const [name, setName] = useState("");
  const [channel, setChannel] = useState<"cli" | "mcp">("cli");
  const [made, setMade] = useState<(ApiToken & { token: string; api_url: string | null }) | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  return (
    <Card id="tokens" className="scroll-mt-20">
      <Card.Header>
        <Card.Title>{t.heading}</Card.Title>
        <Card.Description>{t.help}</Card.Description>
      </Card.Header>
      <Card.Content className="flex flex-col gap-4">
        {made && (
          <Alert status="success">
            <Alert.Content className="flex min-w-0 flex-col gap-2">
              <Alert.Title>{t.once}</Alert.Title>
              <Copyable text={made.token} label={t.copy} />
              {made.channel === "cli" && made.api_url && (
                <>
                  <p className="text-sm">{t.loginWith}</p>
                  <Copyable text={`pz login ${made.api_url}`} label={t.copy} />
                </>
              )}
            </Alert.Content>
          </Alert>
        )}
        {tokens.length > 0 && (
          <ul className="flex flex-col divide-y divide-separator">
            {tokens.map((k) => (
              <li key={k.id} className="flex items-center gap-3 py-2 text-sm">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{k.name}</span>
                  <span className="text-xs text-muted">
                    <span className="font-mono">{k.prefix}…</span> · {t.for[k.channel]} ·{" "}
                    {k.last_used_at
                      ? t.lastUsed.replace("{when}", formatDate(k.last_used_at, { locale, timeZone }))
                      : t.neverUsed}
                  </span>
                </span>
                <ConfirmDelete
                  label={`${t.revoke}: ${k.name}`}
                  title={t.revokeTitle.replace("{name}", k.name)}
                  urls={[`/api/versions/tokens/${k.id}`]}
                  onDeleted={() => {
                    if (made?.id === k.id) setMade(null);
                    router.refresh();
                  }}
                >
                  <p>{t.revokeBody}</p>
                </ConfirmDelete>
              </li>
            ))}
          </ul>
        )}
        <form
          className="flex flex-col gap-3"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError(null);
            try {
              setMade(await callVersions("tokens", "POST", dict.errors.codes, { name, channel }));
              setName("");
              router.refresh();
            } catch (x) {
              setError((x as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <TextField value={name} onChange={setName} isRequired>
            <Label>{t.name}</Label>
            <Input autoComplete="off" maxLength={120} placeholder={t.namePlaceholder} />
          </TextField>
          <fieldset className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
            <legend className="sr-only">{t.use}</legend>
            {(["cli", "mcp"] as const).map((c) => (
              <label key={c} className="flex cursor-pointer items-center gap-2">
                <input
                  type="radio"
                  name="token-channel"
                  className="accent-accent"
                  checked={channel === c}
                  onChange={() => setChannel(c)}
                />
                {t.for[c]}
              </label>
            ))}
          </fieldset>
          {error && <p className="text-sm text-danger">{error}</p>}
          <Button type="submit" className="self-start" isPending={busy} isDisabled={!name.trim()}>
            {t.create}
          </Button>
        </form>
      </Card.Content>
    </Card>
  );
}
