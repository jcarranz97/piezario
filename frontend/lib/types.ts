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

// --- Sources and syncs -------------------------------------------------------

export type SyncStatus = "never_run" | "running" | "ok" | "failed";
export type SyncChangeKind =
  | "created"
  | "updated"
  | "moved"
  | "suspected_move"
  | "removed"
  | "adopted";

export type Source = {
  catalog_id: string;
  repo_url: string;
  repo_full_name: string;
  branch: string;
  subdirectory: string | null;
  has_token: boolean;
  token_expires_at: string | null;
  sync_interval_minutes: number | null;
  last_commit_sha: string | null;
  last_synced_at: string | null;
  last_status: SyncStatus;
  last_error: string | null;
};

export type SyncWarning = {
  code: string;
  message: string;
  details: Record<string, unknown>;
};

export type SyncRun = {
  id: string;
  status: SyncStatus;
  trigger: "manual" | "schedule" | "import";
  commit_sha: string | null;
  started_at: string;
  finished_at: string | null;
  stats: Record<string, number>;
  warnings: SyncWarning[];
  error: string | null;
  error_code: string | null;
};

/** What can be copied from a repository on its own, in the order shown. */
export const IMPORT_PARTS = [
  "projects",
  "fonts",
  "icons",
  "profiles",
  "filaments",
  "supplies",
  "rates",
  "settings",
] as const;
export type ImportPart = (typeof IMPORT_PARTS)[number];

/** The one copy a hosted catalog was filled with (FR-324). */
export type CatalogImport = {
  repo_url: string;
  repo_full_name: string;
  branch: string;
  subdirectory: string | null;
  has_token: boolean;
  parts: ImportPart[];
  run: SyncRun;
};

export type SyncChange = {
  id: string;
  kind: SyncChangeKind;
  project_id: string | null;
  candidate_project_id: string | null;
  previous_path: string | null;
  new_path: string | null;
  match_confidence: string | null;
  resolved_at: string | null;
};

export type SyncReview = {
  sync: SyncRun | null;
  awaiting_review: SyncChange[];
  changes: SyncChange[];
};

// --- Projects and files ------------------------------------------------------

export type FileKind =
  | "print"
  | "mesh"
  | "cad"
  | "script"
  | "electronics"
  | "firmware"
  | "image"
  | "doc"
  | "other";

export type Capability =
  | "printable"
  | "parametric"
  | "editable"
  | "electronics"
  | "firmware"
  | "kit";

export type ProjectCard = {
  id: string;
  path: string;
  title: string;
  description: string | null;
  categories: string[];
  tags: string[];
  capabilities: Capability[];
  cover_file_id: string | null;
  has_readme: boolean;
  has_printable_files: boolean;
  declared_date: string | null;
  content_updated_at: string;
  /** Created on the server; not in the catalog's repository (FR-293). */
  server_only: boolean;
  /** Put away: hidden from the grid unless asked for (FR-325). */
  archived: boolean;
  /** Never released: only who looks for it sees it. */
  unreleased: boolean;
  /** The shops it is sold in. */
  places: string[];
};

/** Where a project is sold. */
export type Listing = { id: string; place: string; url: string };

export type Facet = { value: string; count: number };

export type ProjectPage = {
  items: ProjectCard[];
  total: number;
  limit: number;
  offset: number;
  facets: { categories: Facet[]; tags: Facet[]; capabilities: Facet[]; places: Facet[] };
  /** How many are put away, shown here or not. */
  archived_count: number;
  unreleased_count: number;
};

export type ProjectFile = {
  id: string;
  rel_path: string;
  name: string;
  kind: FileKind;
  is_output: boolean;
  size_bytes: number;
  origin: "upload" | "github" | "generated";
  /** What a `.3mf`'s slicer recorded; null until the worker reads it. */
  slice: SliceSummary | null;
  /** The change that last altered it; null when git keeps the history. */
  change: number | null;
};

export type SliceSummary = {
  sliced: boolean;
  plates: number;
  grams: string | null;
  seconds: number | null;
  printer: string | null;
  nozzle: string | null;
  supports: boolean | null;
  filaments: {
    slot: number;
    type: string | null;
    color: string | null;
    grams: number | null;
    metres: number | null;
  }[];
  error: string | null;
};

export type DownloadLink = {
  url: string;
  expires_at: string;
  filename: string;
  size_bytes: number;
};

export type ProjectDetail = ProjectCard & {
  /** Members may edit its README, path and files here. */
  editable: boolean;
  /** The project itself, when this is one of its changes. */
  origin_id: string;
  /** Which change this is, the latest, and the one everybody uses, with its
   *  release. All null when a repository keeps the history. */
  change: number | null;
  head: number | null;
  released_change: number | null;
  release: number | null;
  listings: Listing[];
  body: string;
  status: string | null;
  materials: string[];
  printers: string[];
  profiles: string[];
  source_url: string | null;
  license: string | null;
  failure_risk: string | null;
  labor_minutes: string | null;
  labor_basis: "part" | "plate";
  shipping_cost: string | null;
  markup_percent: string | null;
  discount_percent: string | null;
  yield_units: number;
  preferred_filament_key: string | null;
  import_warnings: string[];
  /** The README's customize: block; the form comes from /customizer. */
  customize: Record<string, unknown> | null;
  files: ProjectFile[];
};

export type ProjectLookup = {
  project: ProjectDetail | null;
  redirect_to: string | null;
};

// --- Uploads -----------------------------------------------------------------

export type UploadStatus = "receiving" | "processing" | "done" | "failed" | "cancelled";

export type Upload = {
  id: string;
  project_id: string;
  filename: string;
  target_dir: string;
  size_bytes: number;
  sha256: string | null;
  received_bytes: number;
  status: UploadStatus;
  error_code: string | null;
  error: string | null;
  result: {
    files?: string[];
    replaced?: string[];
    skipped?: string[];
    unchanged?: string[];
    /** The change it made. */
    change?: number | null;
  };
  chunk_bytes: number;
};

export type UploadCheck = {
  filename: string;
  target_dir: string;
  rel_path: string;
  status: "new" | "identical" | "replaces";
  existing_origin: "upload" | "github" | "generated" | null;
  existing_size_bytes: number | null;
  existing_updated_at: string | null;
};

export type ReadmeFields = {
  title: string | null;
  description: string | null;
  status: string | null;
  source: string | null;
  license: string | null;
  date: string | null;
  tags: string[];
  materials: string[];
  printers: string[];
  profiles: string[];
};

export type Readme = {
  fields: ReadmeFields;
  other_yaml: string;
  body: string;
  /** The change it was read at, given back when saving. */
  change: number | null;
};

// --- Changes and releases (FR-326 to FR-342) -----------------------------------------

export type Differences = {
  added: string[];
  changed: string[];
  renamed: { from_path: string; to_path: string }[];
  removed: string[];
};

export type Change = {
  number: number;
  path: string;
  /** What made it, to put into words when it has no description. */
  event: string;
  message: string;
  author: string | null;
  channel: "web" | "cli" | "mcp" | "sync" | "system";
  restored_from: number | null;
  /** The releases it is, the latest first. */
  releases: number[];
  kept: boolean;
  purged_at: string | null;
  created_at: string;
  files: number;
  size_bytes: number;
  differences: Differences;
};

export type ChangePage = {
  items: Change[];
  total: number;
  head: number;
  released_change: number | null;
  release: number | null;
};

export type Release = {
  number: number;
  change: number;
  notes: string;
  author: string | null;
  channel: string;
  created_at: string;
};

/** What releasing would bring to everybody. */
export type ReleasePreview = {
  release: number;
  change: number;
  changes: Change[];
  unreleased_neighbours: { project_id: string; path: string; head: number; released_change: number | null }[];
};

export type ChangeFile = {
  path: string;
  kind: string;
  is_output: boolean;
  size_bytes: number;
  sha256: string;
  renamed_from: string | null;
  purged: boolean;
};

export type ChangeDetail = Change & { listing: ChangeFile[] };

export type FileDifference = {
  path: string;
  status: "added" | "changed" | "renamed" | "removed";
  from_path: string | null;
  diff: string | null;
  reason: "binary" | "large" | "purged" | null;
};

export type Comparison = { from_change: number; to_change: number; files: FileDifference[] };

export type PurgeReport = {
  plan: string;
  done: boolean;
  changes: number;
  files: number;
  freed_bytes: number;
  projects: { project_id: string; path: string; title: string; changes: number[] }[];
};

export type ApiToken = {
  id: string;
  name: string;
  prefix: string;
  channel: "cli" | "mcp";
  last_used_at: string | null;
  created_at: string;
};

// --- Fonts & icons -------------------------------------------------------------

export type AssetTree = "fonts" | "icons";

export type Asset = {
  id: string;
  tree: AssetTree;
  rel_path: string;
  name: string;
  size_bytes: number;
  content_hash: string;
  origin: "github" | "upload" | "generated";
};

export type LicenseRef = { asset_id: string; label: string | null };

export type Font = Asset & {
  family: string;
  style: string;
  format: string;
  css_id: string;
  categories: string[];
  license: LicenseRef | null;
};

export type Icon = Asset & { title: string; categories: string[]; license: LicenseRef | null };

export type IconFolder = {
  path: string;
  description: string | null;
  tags: string[];
  source: string | null;
  license: string | null;
  body: string;
  readme: Asset | null;
  license_file: Asset | null;
};

export type FontList = { fonts: Font[]; licenses: Asset[] };
export type IconList = { icons: Icon[]; folders: IconFolder[] };
export type AssetAdded = { asset: Asset; outcome: "created" | "replaced" | "unchanged" };
export type OnlineIcon = { id: string; title: string; url: string };
export type IconSearch = {
  term: string;
  count: number;
  start: number;
  icons: OnlineIcon[];
  next_start: number | null;
};

// --- Inventory and rates (FR-113 to FR-131). Money arrives as strings. ---

export type CostSettings = {
  currency: string;
  filament_per_kg: string | null;
  filament_per_kg_by_type: Record<string, string>;
  failure_risk_low: string;
  failure_risk_medium: string;
  failure_risk_high: string;
  printer_price: string | null;
  maintenance_cost: string | null;
  lifespan_hours: string | null;
  power_watts: string | null;
  electricity_per_kwh: string | null;
  labor_per_hour: string | null;
  shipping_cost: string | null;
  markup_percent: string | null;
  tax_percent: string | null;
  seeded: boolean;
};

export type FilamentColor = { name: string; hex: string | null };

export type Filament = {
  id: string;
  key: string;
  name: string;
  material: string | null;
  brand: string | null;
  price_per_kg: string | null;
  notes: string | null;
  colors: FilamentColor[];
};

export type Purchase = {
  id: string;
  purchased_on: string | null;
  url: string | null;
  notes: string | null;
  package_price: string | null;
  package_quantity: string | null;
  counts_toward_price: boolean;
};

export type Supply = {
  id: string;
  key: string;
  name: string;
  unit: string;
  category: string | null;
  description: string | null;
  photo_hash: string | null;
  photo_filename: string | null;
  unit_price: string | null;
  purchases: Purchase[];
};

export type InventorySection = "cost" | "filaments" | "supplies";

export type InventoryDiff = {
  id: string;
  section: InventorySection;
  item_key: string;
  field: string;
  kind: "only_in_file" | "only_in_web" | "changed";
  file_value: unknown;
  web_value: unknown;
  kept: boolean;
};

export type InventoryReview = {
  seeded: boolean;
  compared: boolean;
  differences: InventoryDiff[];
};

export type InventoryImported = { imported: boolean; differences: number; warnings: string[] };

// ---------------------------------------------------------------- costing

export type CostRows = {
  components: string | null;
  filament: string | null;
  machine: string | null;
  supplies: string | null;
  packaging: string | null;
  shipping: string | null;
  labor: string | null;
};

export type CostFile = {
  file_id: string;
  rel_path: string;
  grams: string | null;
  seconds: string | null;
  filament: string | null;
  machine: string | null;
  per_material: boolean;
  materials: { type: string | null; grams: string; rate: string; cost: string; color: string | null }[];
};

export type CostGroup = {
  name: string;
  is_estimate: boolean;
  file_count: number;
  files: CostFile[];
  rows: CostRows;
  own_landed: string;
  landed: string;
  markup_percent: string | null;
  profit: string | null;
  components_profit: string;
  discount_percent: string | null;
  discount: string;
  total: string;
  tax_percent: string | null;
  tax: string | null;
  price: string;
  effective_markup_percent: string | null;
};

export type CostLine = {
  kind: "supply" | "packaging";
  key: string;
  name: string | null;
  unit: string | null;
  quantity: string;
  unit_price: string | null;
  line_total: string | null;
};

export type CostComponent = {
  reference: string;
  project_id: string | null;
  path: string | null;
  title: string | null;
  cover_file_id: string | null;
  quantity: number;
  include: string[];
  group: string | null;
  file_count: number;
  unit_cost: string;
  unit_profit: string;
  line_cost: string;
  line_profit: string;
  issue: string | null;
};

export type CostCard = {
  /** The change it prices: a new one, after setting a price. */
  change: number | null;
  currency: string;
  filament_key: string | null;
  filament_options: { key: string; name: string; material: string | null; price_per_kg: string | null }[];
  groups: CostGroup[];
  lines: CostLine[];
  components: CostComponent[];
  unresolved_supplies: string[];
  rates: {
    risk_level: string;
    risk_factor: string;
    machine: { depreciation: string; electricity: string; risk: string; per_hour: string } | null;
    labor_per_hour: string;
    labor_minutes: string | null;
    labor_basis: string;
    yield_units: number;
    filament_per_kg: string | null;
    filament_per_kg_by_type: Record<string, string>;
  };
  pricing: {
    markup: "web" | "readme" | "catalog" | "none";
    discount: "web" | "readme" | "none";
    readme_markup_percent: string | null;
    readme_discount_percent: string | null;
    editable_readme: boolean;
  };
  notes: string[];
  /** The slice from the Lab it is guessed from, until one is saved. */
  unsaved: { slice_id: string; name: string; file_kind: "project" | "run"; file_id: string | null } | null;
};

export type SupplyUse = {
  project_id: string;
  path: string;
  title: string;
  kind: "supply" | "packaging";
  quantity: string;
};

export type PricingDifference = {
  project_id: string;
  path: string;
  title: string;
  field: "markup_percent" | "discount_percent";
  readme_value: string | null;
  web_value: string | null;
};

/** One option of a customizer select; `hex` for a filament colour. */
export type CustomizerChoice = {
  label: string;
  value: string | number | boolean;
  hex?: string | null;
  /** A catalog font's format and hash, to draw the option in the font. */
  font_format?: string | null;
  content_hash?: string | null;
};

export type CustomizerMultiPart = {
  key: string;
  label: string;
  type: string;
  source: string | null;
  placeholder: string | null;
  default: string | null;
  width: string;
};

export type CustomizerParam = {
  name: string;
  opt: string;
  secondary: string | null;
  label: string;
  help: string;
  type: string;
  choices: CustomizerChoice[] | null;
  default: string | number | boolean | null;
  default_hint: string | null;
  required: boolean;
  placeholder: string | null;
  source: string | null;
  depends_on: { name: string; map: Record<string, string | number | boolean> } | null;
  multiple: {
    add_label: string;
    empty_label: string | null;
    separator: string;
    parts: CustomizerMultiPart[];
  } | null;
  entries: string[];
};

export type CustomizerForm = {
  enabled: boolean;
  available: boolean;
  error: string | null;
  script: string | null;
  runtime: string;
  help: string;
  basic: CustomizerParam[];
  advanced: { title: string; params: CustomizerParam[] }[];
  /** Values a member saved as where the form starts. */
  saved?: Record<string, unknown> | null;
  saved_at?: string | null;
};

export type CustomizerRun = {
  id: string;
  /** What a member calls it. */
  name: string | null;
  project_id: string;
  status: "queued" | "running" | "done" | "failed";
  cache_hit: boolean;
  position: number | null;
  /** While it runs: preparing, starting, generating or saving. */
  stage: string | null;
  /** How long this project's runs usually take. */
  expected_seconds: number | null;
  params: Record<string, unknown>;
  argv: string[];
  runtime: string;
  channel: string;
  requested_by: string | null;
  error: string | null;
  log_tail: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  expired: boolean;
  /** Made in the Lab from its files, and how often those were printed. */
  slices: number;
  prints: number;
  files: { id: string; rel_path: string; size_bytes: number }[];
};

// --- Slicing and the Lab (FR-299 to FR-308, FR-318, FR-319) ------------------

export type SlicerStatus = "installing" | "testing" | "installed" | "active" | "failed" | "removed";

export type SlicerVersion = {
  id: string;
  family: string;
  version: string;
  status: SlicerStatus;
  stage: string | null;
  error: string | null;
  release_url: string | null;
  source_url: string | null;
  sha256: string | null;
  upstream_sha256: string | null;
  size_bytes: number | null;
  test_result: { ok: boolean; seconds: number | null; grams: number | null; error: string | null; at: string } | null;
  created_at: string;
  installed_at: string | null;
  activated_at: string | null;
};

export type SlicerFamily = {
  key: string;
  label: string;
  repo: string;
  active: SlicerVersion | null;
  versions: SlicerVersion[];
};

export type SlicerRelease = {
  tag: string;
  version: string;
  name: string;
  published_at: string | null;
  prerelease: boolean;
  html_url: string;
  asset_name: string;
  size: number;
  sha256: string | null;
  installed: boolean;
};

export type SlicerPreset = {
  ref: string;
  name: string;
  kind: "machine" | "process" | "filament";
  source: "system" | "catalog";
  vendor: string | null;
  scope: string | null;
  facts: Record<string, unknown>;
};

export type PresetChoice = {
  family: string;
  version: string;
  machines: string[];
  processes: string[];
  filaments: string[];
  all_machines: string[];
  all_processes: string[];
  all_filaments: string[];
};

/** A colour of an inventory filament, to print a slot with. */
export type Spool = {
  filament_id: string;
  name: string;
  brand: string | null;
  material: string | null;
  price_per_kg: string | null;
  color: string | null;
  hex: string | null;
};

export type SlicerPresets = {
  family: string;
  version: string;
  machine: SlicerPreset | null;
  machines: SlicerPreset[];
  processes: SlicerPreset[];
  filaments: SlicerPreset[];
  /** The refs to start with, when the catalog set some. */
  default_process: string | null;
  default_filament: string | null;
  /** The project's own, which come first; filaments by slot. */
  project_process: string | null;
  /** What the project's README names. */
  readme_process: string | null;
  readme_filament: string | null;
  project_filaments: Record<string, string>;
};

export type LabFile = {
  kind: "project" | "run";
  id: string;
  name: string;
  rel_path: string;
  size_bytes: number;
  project_id: string;
  project_title: string;
  /** Null once the project is deleted. */
  project_path: string | null;
  catalog_id: string;
};

export type LabSource = {
  file: LabFile;
  plates: number;
  /** ``used``: the part prints with it, rather than the file only listing it. */
  slots: { slot: number; color: string | null; type: string | null; preset: string | null; used: boolean }[];
  saved_machine: string | null;
  saved_process: string | null;
  family: string | null;
  machine: string | null;
  process: string | null;
  filaments: (string | null)[];
};

export type SliceCost = {
  currency: string;
  filament: string | null;
  machine: string | null;
  total: string | null;
  note: string | null;
};

/** What one plate of a slice takes to print. */
export type SlicePlate = {
  plate: number;
  names: string[];
  seconds: number | null;
  /** Heating, homing and the purge line, within `seconds`. */
  prepare_seconds: number | null;
  layers: number | null;
  filament_changes: number | null;
  bed_type: string | null;
  bed_temperature: number | null;
  grams: number | null;
  filaments: { slot: number; type: string | null; color: string | null; grams: number | null; metres: number | null }[];
  cost: SliceCost | null;
};

/** One process setting, named as the slicers name it. */
export type ProcessSetting = {
  key: string;
  label: string;
  kind: "bool" | "int" | "float" | "percent" | "float_or_percent" | "choice";
  tab: string;
  group: string;
  unit: string | null;
  low: number;
  high: number;
  choices: [string, string][];
  advanced: boolean;
  /** Another setting, values, and whether it must be anything but those. */
  when: [string, string[], boolean][];
  /** What the preset makes it. */
  value: string;
};

export type ProcessSettings = {
  settings: ProcessSetting[];
  /** What the file changes, which comes over what the project does. */
  own: Record<string, string>;
  /** What the file changes and cannot be used. */
  left_out: string[];
  project: Record<string, string>;
};

export type SliceJob = {
  id: string;
  /** What a member calls it. */
  name: string | null;
  status: "queued" | "running" | "done" | "failed";
  stage: string | null;
  error: string | null;
  log_tail: string | null;
  family: string;
  version: string;
  presets: {
    machine: { ref: string; name: string };
    process: { ref: string; name: string; changes?: Record<string, string> };
    filaments: { ref: string; name: string; spool?: { name: string; color: string | null; hex: string | null } }[];
  };
  /** Process settings it was made with instead of the preset's. */
  changes: { label: string; value: string; used: string | null }[];
  input_name: string;
  project_id: string | null;
  project_title: string | null;
  file_kind: "project" | "run" | null;
  file_id: string | null;
  summary: {
    sliced: boolean;
    plates: number;
    grams: number | null;
    seconds: number | null;
    filaments: { slot: number; type: string | null; color: string | null; grams: number | null; metres: number | null }[];
  } | null;
  cost: SliceCost | null;
  plates: SlicePlate[];
  files: { id: string; name: string; size_bytes: number; plate: number | null }[];
  cache_hit: boolean;
  /** Where in its project it was saved, if it is. */
  saved_as: string | null;
  /** The change a save made. */
  saved_change?: number | null;
  /** Times a member noted it was printed. */
  prints: number;
  last_printed_at: string | null;
  comments: { id: string; body: string; author: string | null; mine: boolean; created_at: string }[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

// --- Printers (FR-309 to FR-311) ---------------------------------------------

export type PrinterState = "connecting" | "idle" | "printing" | "paused" | "finished" | "error" | "offline";

export type PrinterKind = "moonraker" | "bambu";

/** A toolhead, or a slot of a filament unit feeding the one nozzle. */
export type Toolhead = {
  tool: number;
  nozzle: number | null;
  temperature: number | null;
  target: number | null;
  active: boolean;
  filament: { type: string | null; color: string | null } | null;
};

export type Printer = {
  id: string;
  name: string;
  kind: PrinterKind;
  address: string;
  port: number;
  has_api_key: boolean;
  model: string | null;
  serial: string | null;
  firmware: string | null;
  nozzles: number[];
  state: PrinterState;
  /** The last it said; kept while offline. */
  status: {
    error: string | null;
    job: string | null;
    progress: number | null;
    elapsed: number | null;
    remaining: number | null;
    layer: number | null;
    layers: number | null;
    bed: { temperature: number | null; target: number | null };
    /** Of a printer with one nozzle for all its slots. */
    nozzle?: { diameter: number | null; temperature: number | null; target: number | null };
    toolheads: Toolhead[];
  } | null;
  status_at: string | null;
  contact_error: string | null;
  /** Said clear since the last print; without it nothing starts. */
  bed_clear: boolean;
  /** Of what it is printing, when it was not sent from here. */
  has_picture: boolean;
  /** What it prints for the catalog, then what waits. */
  jobs: PrintJob[];
};

export type PrintSlot = { slot: number; tool: number; type: string | null; color: string | null; grams: number | null };

/** Something in the way of a print, or worth a second look. */
export type PrintFinding = { level: "refused" | "warning"; code: string; facts: Record<string, string> };

export type PrintJob = {
  id: string;
  printer_id: string;
  printer: string;
  project_id: string | null;
  slice_id: string | null;
  /** What was sliced, to open it in the Lab; null once it is gone. */
  file_kind: "project" | "run" | null;
  file_id: string | null;
  project_path: string | null;
  plate: number;
  name: string;
  /** Its name on the printer. */
  filename: string;
  has_picture: boolean;
  slots: PrintSlot[];
  estimated_seconds: number | null;
  status: "queued" | "uploading" | "printing" | "paused" | "finished" | "failed" | "cancelled";
  /** Asked for and not done yet. */
  command: "pause" | "resume" | "cancel" | null;
  error: string | null;
  requested_by: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  reported_seconds: number | null;
};

export type PrinterScan = {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  found: { kind: PrinterKind; address: string; port: number; name: string; model: string; nozzles: number[]; added: boolean }[];
  error: string | null;
};
