"use client";

/** Folder paths with how many items sit at or under each, for a sidebar. */
export function folderCounts(categoryLists: string[][]): [string, number][] {
  const counts = new Map<string, number>();
  for (const cats of categoryLists) {
    for (let i = 1; i <= cats.length; i++) {
      const key = cats.slice(0, i).join("/");
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return [...counts.entries()].sort(([a], [b]) => a.localeCompare(b));
}

/** A clickable, indented folder list; "" is everything. */
export function FolderList({
  allLabel,
  total,
  folders,
  selected,
  onSelect,
}: {
  allLabel: string;
  total: number;
  folders: [string, number][];
  selected: string;
  onSelect: (path: string) => void;
}) {
  const item = (path: string, label: string, count: number, depth: number) => (
    <li key={path || "__all"}>
      <button
        type="button"
        onClick={() => onSelect(path)}
        aria-current={selected === path ? "true" : undefined}
        style={{ paddingLeft: `${0.5 + depth * 0.9}rem` }}
        className={`flex w-full items-center justify-between gap-2 rounded-md py-1 pr-2 text-left text-sm ${
          selected === path ? "bg-default font-medium" : "text-muted hover:bg-default hover:text-foreground"
        }`}
      >
        <span className="truncate">{label}</span>
        <span className="text-xs text-muted">{count}</span>
      </button>
    </li>
  );
  return (
    <ul className="flex flex-col gap-0.5">
      {item("", allLabel, total, 0)}
      {folders.map(([path, count]) => {
        const parts = path.split("/");
        return item(path, parts[parts.length - 1], count, parts.length);
      })}
    </ul>
  );
}

/** Whether `categories` sits at or under the folder `path`. */
export function isUnder(categories: string[], path: string): boolean {
  if (!path) return true;
  const joined = categories.join("/");
  return joined === path || joined.startsWith(`${path}/`);
}
