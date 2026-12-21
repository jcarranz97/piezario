"use client";

import { useEffect } from "react";

/**
 * Open the page at its top. Next.js keeps the scroll position when it
 * judges the new page already in view, which put a project opened from
 * far down the grid partway through its README. Back navigation still
 * restores the grid's position: that is the browser's, not this page's.
 */
export function ScrollToTop({ deps }: { deps: string }) {
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [deps]);
  return null;
}
