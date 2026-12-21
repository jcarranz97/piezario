import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { ProjectFile } from "@/lib/types";
import { fileUrl } from "@/lib/urls";

/**
 * A project's README, rendered on the server.
 *
 * READMEs are written to be read from inside the project's folder, so they
 * point at siblings relatively (`![plate](out/plate.png)`). Each relative
 * target is resolved against the project's own files and rewritten to
 * that file's route; one that names no stored file — a path outside the
 * project, a typo — is left unlinked rather than pointing anywhere.
 * react-markdown renders no raw HTML, so a README cannot inject markup.
 */
function resolver(files: ProjectFile[]) {
  const byPath = new Map(files.map((f) => [f.rel_path, f.id]));
  return (target: string | undefined): string | undefined => {
    if (!target) return undefined;
    if (/^(https?:|mailto:|#)/i.test(target)) return target;
    if (/^[a-z][a-z0-9+.-]*:/i.test(target) || target.startsWith("/")) return undefined;
    const [raw, hash] = target.split("#", 2);
    let path: string;
    try {
      path = decodeURIComponent(raw.split("?")[0]);
    } catch {
      return undefined;
    }
    const parts: string[] = [];
    for (const segment of path.split("/")) {
      if (segment === "" || segment === ".") continue;
      if (segment === "..") {
        if (parts.length === 0) return undefined;
        parts.pop();
      } else parts.push(segment);
    }
    const id = byPath.get(parts.join("/"));
    return id ? fileUrl(id) + (hash ? `#${hash}` : "") : undefined;
  };
}

export function Readme({ body, files }: { body: string; files: ProjectFile[] }) {
  const resolve = resolver(files);
  return (
    <div className="readme">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          img: ({ src, alt }) => {
            const url = resolve(typeof src === "string" ? src : undefined);
            // eslint-disable-next-line @next/next/no-img-element
            return url ? <img src={url} alt={alt ?? ""} loading="lazy" /> : <span>{alt}</span>;
          },
          a: ({ href, children }) => {
            const url = resolve(href);
            if (!url) return <span>{children}</span>;
            const external = /^https?:/i.test(url);
            return (
              <a
                href={url}
                target={external ? "_blank" : undefined}
                rel={external ? "noreferrer" : undefined}
              >
                {children}
              </a>
            );
          },
        }}
      >
        {body}
      </Markdown>
    </div>
  );
}
