import { notFound } from "next/navigation";

import { SlicersAdmin } from "@/components/admin/slicers-admin";
import { apiGet } from "@/lib/api";
import { requireSession } from "@/lib/session";
import type { SlicerFamily } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function AdminSlicersPage() {
  const { user, token } = await requireSession();
  if (user.role !== "admin") notFound();
  const families = await apiGet<SlicerFamily[]>("/admin/slicers", token);
  return <SlicersAdmin initial={families} />;
}
