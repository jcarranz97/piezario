/** Shapes the backend returns; mirrors the backend schemas.py modules. */

export type PlatformRole = "user" | "admin";
export type MemberRole = "owner" | "editor";
export type SourceType = "github" | "hosted";
export type Locale = "es" | "en";

export type User = {
  id: string;
  username: string;
  email: string;
  display_name: string | null;
  role: PlatformRole;
  preferred_locale: Locale;
  active: boolean;
  created_at: string;
};

export type Membership = {
  catalog_id: string;
  slug: string;
  name: string;
  role: MemberRole;
};

export type Me = User & { memberships: Membership[] };

export type UserList = {
  items: User[];
  total: number;
  limit: number;
  offset: number;
};

export type Catalog = {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  source_type: SourceType;
  exclude: string[];
  output_dirs: string[];
  project_count: number;
  file_count: number;
  total_bytes: number;
  created_at: string;
  my_role: MemberRole;
  member_count: number;
};

export type Member = {
  user_id: string;
  username: string;
  display_name: string | null;
  role: MemberRole;
  since: string;
};

export type MemberCandidate = {
  user_id: string;
  username: string;
  display_name: string | null;
};

export type AuditEntry = {
  id: string;
  actor: string | null;
  channel: "web" | "mcp" | "sync" | "system";
  action: string;
  target_type: string;
  details: Record<string, unknown>;
  created_at: string;
};
