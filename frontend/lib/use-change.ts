"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

/**
 * Go and look at the change something just made: the page shows what
 * everybody uses unless told otherwise. With none made, or the same one,
 * the page is only brought up to date.
 */
export function useShowChange(): (change: number | null | undefined) => void {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  return useCallback(
    (change) => {
      if (change && params.get("change") !== String(change)) {
        const next = new URLSearchParams(params.toString());
        next.delete("release");
        next.set("change", String(change));
        router.push(`${pathname}?${next}`, { scroll: false });
      }
      router.refresh();
    },
    [params, pathname, router],
  );
}
