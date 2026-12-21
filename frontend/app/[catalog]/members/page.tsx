import { MembersManager } from "@/components/catalogs/members-manager";
import { loadCatalog } from "@/lib/catalog-context";
import { listMembers } from "@/lib/catalogs.api";

export const dynamic = "force-dynamic";

export default async function MembersPage({
  params,
}: {
  params: Promise<{ catalog: string }>;
}) {
  const { catalog: slug } = await params;
  const { user, token, catalog } = await loadCatalog(slug);
  const members = await listMembers(token, catalog.id);
  return (
    <MembersManager catalog={catalog} members={members} currentUserId={user.id} />
  );
}
