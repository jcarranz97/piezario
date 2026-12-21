import { notFound } from "next/navigation";

import { UsersTable } from "@/components/admin/users-table";
import { apiGet } from "@/lib/api";
import { requireSession } from "@/lib/session";
import type { UserList } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function AdminUsersPage() {
  const { user, token } = await requireSession();
  if (user.role !== "admin") notFound();
  const users = await apiGet<UserList>("/users?limit=200", token);
  return <UsersTable users={users.items} currentUserId={user.id} />;
}
