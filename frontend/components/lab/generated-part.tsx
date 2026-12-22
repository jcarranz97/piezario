"use client";

import { Alert, Button, Card, Spinner } from "@heroui/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { LuFlaskConical, LuLayers } from "react-icons/lu";

import { RunProgress, SLICEABLE } from "@/components/customizer/run-progress";
import { useI18n } from "@/i18n/provider";
import type { CustomizerRun } from "@/lib/types";
import { formatBytes } from "@/lib/urls";

const POLL_MS = 1500;

/**
 * A customizer run followed from the Lab: its progress, then its part.
 *
 * One printable file opens by itself; several (a barrel and its cap)
 * are offered. A 3MF is preferred to an STL of the same part, since it
 * carries the colours.
 */
export function GeneratedPart({ slug, runId }: { slug: string; runId: string }) {
  const { dict } = useI18n();
  const t = dict.lab;
  const router = useRouter();
  const [run, setRun] = useState<CustomizerRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const r = await fetch(`/api/customizer-runs/${runId}`, { cache: "no-store" });
        const body = await r.json().catch(() => null);
        if (!live) return;
        if (r.ok) {
          setError(null);
          setRun(body as CustomizerRun);
          if (body.status === "done" || body.status === "failed") return;
        } else {
          setError(body?.error?.message ?? `HTTP ${r.status}`);
          if (r.status < 500) return; // not ours to see, or gone: no use asking again
        }
      } catch {
        if (!live) return;
        setError(dict.customizer.unreachable);
      }
      timer = setTimeout(poll, POLL_MS);
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [runId, dict]);

  const done = run?.status === "done";
  const sliceable = done && !run.expired ? run.files.filter((f) => SLICEABLE.test(f.rel_path)) : [];
  const projects = sliceable.filter((f) => /\.3mf$/i.test(f.rel_path));
  const files = projects.length > 0 ? projects : sliceable;
  const only = files.length === 1 ? files[0].id : null;

  // Replaced, not pushed: going back returns to the form, not to this page.
  useEffect(() => {
    if (only) router.replace(`/${slug}/lab?kind=run&file=${only}`);
  }, [only, router, slug]);

  const failure =
    run?.status === "failed"
      ? (run.error ?? dict.errors.generic)
      : done && run.expired
        ? t.runExpired
        : done && files.length === 0
          ? t.nothingToSlice
          : error;

  return (
    <Card className="mx-auto w-full max-w-2xl">
      <Card.Header>
        <Card.Title className="flex items-center gap-2">
          <LuFlaskConical aria-hidden /> {t.lab}
        </Card.Title>
        {!failure && <Card.Description>{files.length > 1 ? t.chooseGenerated : t.generatingHelp}</Card.Description>}
      </Card.Header>
      <Card.Content className="flex flex-col gap-3">
        {failure ? (
          <Alert status="danger">
            <Alert.Indicator />
            <Alert.Content>
              {run?.status === "failed" && <Alert.Title>{dict.customizer.refused}</Alert.Title>}
              <Alert.Description className="whitespace-pre-wrap">{failure}</Alert.Description>
            </Alert.Content>
          </Alert>
        ) : files.length > 1 ? (
          <ul className="flex flex-col">
            {files.map((f) => (
              <li key={f.id}>
                <Link
                  href={`/${slug}/lab?kind=run&file=${f.id}`}
                  className="flex items-center gap-3 rounded-md px-2 py-1.5 text-sm hover:bg-default"
                >
                  <LuLayers className="size-4 shrink-0 text-muted" aria-hidden />
                  <span className="min-w-0 flex-1 truncate">{f.rel_path}</span>
                  <span className="shrink-0 text-xs text-muted">{formatBytes(f.size_bytes)}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : run && !done ? (
          <RunProgress run={run} />
        ) : (
          <Spinner />
        )}
        {run?.status === "failed" && run.log_tail && (
          <pre className="max-h-40 overflow-auto rounded-lg border border-separator p-3 text-xs">
            {run.log_tail.split("\n").slice(-15).join("\n")}
          </pre>
        )}
        {failure && (
          <Button variant="secondary" className="self-start" onPress={() => router.back()}>
            {t.goBack}
          </Button>
        )}
      </Card.Content>
    </Card>
  );
}
