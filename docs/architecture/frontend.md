# Frontend Architecture

Next.js 16 (App Router) with React 19, Tailwind v4 and HeroUI v3. The
frontend holds no business logic: it renders what the API returns and
re-checks nothing it is not also enforcing server-side. Its one
architectural job is keeping the session token out of the browser.

## The three layers

The JWT lives in an **httpOnly cookie**, so client JavaScript cannot
read it. Every authenticated call therefore runs server-side, which
forces a clean separation:

- **`lib/*.api.ts`** — raw `fetch` wrappers around the backend. They
  take the bearer `token` as an explicit argument and are imported only
  by server code. Never by a client component.
- **`actions/*.action.ts`** — the `"use server"` files. They read the
  auth cookie, call `lib/*.api.ts`, map error codes to localized
  messages, and `revalidatePath()` after mutations.
- **`components/**/*.tsx`** — mostly `"use client"`. They handle
  interactivity and call server actions. They never touch the cookie or
  the backend directly.

Server components (`app/**/page.tsx`) fetch through `lib/*.api.ts` and
pass plain serializable data down as props.

```mermaid
flowchart TB
    subgraph Browser["Browser — no token, ever"]
        CC["Client component<br/>'use client'"]
    end

    subgraph Server["Next.js server"]
        SC["Server component<br/>app/**/page.tsx"]
        ACT["Server action<br/>actions/*.action.ts"]
        LIB["lib/*.api.ts<br/>takes token as an argument"]
        CK[("httpOnly cookie<br/>piez_token")]
    end

    API["FastAPI backend"]

    CC -- "form action / onPress" --> ACT
    SC -- props --> CC
    SC --> LIB
    ACT --> CK
    ACT --> LIB
    LIB -- "Bearer token" --> API
    CC -. "never" .-x API
    CC -. "cannot read" .-x CK

    classDef blocked stroke:#b91c1c,stroke-width:2px,stroke-dasharray:4
    class CC blocked
```

The two crossed edges are the invariant: a client component never
touches the backend and never sees the cookie. Everything authenticated
runs on the server side of that boundary.

## Structure

```text
frontend/
├── next.config.ts          # standalone output, /media rewrite, body size limit
├── proxy.ts                # route guard (Next 16's middleware)
├── app/
│   ├── layout.tsx  providers.tsx  globals.css
│   ├── login/  logout/route.ts
│   ├── page.tsx                        # home: the only catalog, or the list
│   ├── catalogs/                       # the user's catalogs, "New catalog"
│   ├── settings/account/               # profile, password, API tokens for pz and the bot
│   ├── admin/users/                    # create, reset, deactivate (admin only)
│   ├── api/{download,upload}/          # route handlers that inject the token
│   └── [catalog]/                      # catalog slug — LAST segment
│       ├── page.tsx                    # the project grid
│       ├── projects/[...path]/         # project detail, by path with redirects
│       ├── changes/[id]/[number]/      # a project's history, and one change
│       ├── fonts/  icons/
│       ├── filaments/  supplies/  costs/   # the catalog's inventory and rates
│       ├── sync/                       # source, sync status, sync review
│       ├── members/                    # owners manage, editors read
│       └── settings/                   # name, import controls, delete
├── actions/                # auth, users, tokens, catalogs, sources, projects,
│                           # uploads, inventory, cost, customizer
├── lib/                    # api.ts + one *.api.ts per domain + pure helpers
├── components/             # catalog/ project/ files/ cost/ customizer/
│                           # inventory/ fonts/ icons/ layout/ forms/ markdown/
└── i18n/                   # config, server, provider, dictionaries/{en,es}.ts
```

The top bar carries only the app's name — followed by `/ slug` inside a
catalog, as GitHub shows a repository — and the account menu, which
holds **Your catalogs**, the account, user administration for admins,
and sign-out. Most members belong to one catalog, so `/` takes them
straight into it.

Inside a catalog, the everyday pages — projects, fonts, icons, and the
inventory — are tabs. Administration (`sync/`, `members/`, `settings/`)
sits behind a gear button beside the catalog's name, because most
members never open it and a row of tabs they don't use is noise.

Route ordering matters: `[catalog]` is a root-level catch-all, so every
real application route (`settings`, `admin`, `login`, `api`) is a
reserved name the backend refuses for a catalog or a username
(`HANDLE_RESERVED`). Usernames and catalog slugs share one namespace,
so a member page can later live at `/{username}` too.

## `lib/api.ts`

The entire "API client" — no axios, no interceptors, no wrapper class.

```ts
export const AUTH_COOKIE_NAME = "piez_token";

/** Base URL of the backend API (`.../api/v1`). */
export function apiBaseUrl(): string {
  return (
    process.env.API_URL_INTERNAL ??
    process.env.NEXT_PUBLIC_API_URL ??
    "http://localhost:8100/api/v1"
  );
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(status: number, code: string, message: string, details = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

/** Parse a backend error envelope into an {@link ApiError}. */
export async function toApiError(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string; details?: object } } | null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  return new ApiError(
    res.status,
    body?.error?.code ?? "UNKNOWN",
    body?.error?.message ?? "Something went wrong.",
    (body?.error?.details as Record<string, unknown>) ?? {},
  );
}
```

`details` is carried through deliberately. Sync and upload errors put
the file, number or limit a user needs into `details`, and NFR-015
requires the UI to show them rather than a generic failure.

Each domain file follows the same shape: types mirroring the backend
schemas 1:1 in snake_case, a local `authHeaders(token?)`,
`cache: "no-store"` on every call, `404 → null` for single reads, and
`throw await toApiError(res)` for everything else.

```ts
// lib/inventory.api.ts — server-side only.
export async function recordPurchase(
  catalogId: string,
  supplyKey: string,
  payload: PurchasePayload,
  token: string,
): Promise<Purchase> {
  const res = await fetch(
    `${apiBaseUrl()}/catalogs/${catalogId}/supplies/${encodeURIComponent(supplyKey)}/purchases`,
    {
      method: "POST",
      headers: { ...authHeaders(token), "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    },
  );
  if (!res.ok) {
    throw await toApiError(res);
  }
  return (await res.json()) as Purchase;
}
```

## Server actions

The canonical `useActionState` shape, with error codes mapped to
localized copy per domain:

```ts
"use server";

function messageFor(error: unknown, t: Dictionary["supplies"]): string {
  if (error instanceof ApiError) {
    switch (error.code) {
      case "SUPPLY_NOT_FOUND":
        return t.errorNoSuchSupply;
      case "PURCHASE_URL_SCHEME":
        return t.errorUrlScheme;
      case "VALIDATION_ERROR":
        return t.errorInvalid;
      default:
        return t.errorGeneric;
    }
  }
  return t.errorGeneric;
}

export async function recordPurchaseAction(
  catalog: { id: string; slug: string },
  supplyKey: string,
  _prevState: PurchaseState,
  formData: FormData,
): Promise<PurchaseState> {
  const token = (await cookies()).get(AUTH_COOKIE_NAME)?.value;
  const { dict } = await getServerI18n();
  if (!token) {
    redirect(`/login?next=/${catalog.slug}/supplies`);
  }

  const price = Number(formData.get("package_price"));
  const quantity = Number(formData.get("package_quantity"));
  if (!(quantity > 0) || !(price >= 0)) {
    return { error: dict.supplies.errorInvalid };
  }

  try {
    await recordPurchase(catalog.id, supplyKey, {
      package_price: price,
      package_quantity: quantity,
      purchased_on: (formData.get("purchased_on") as string) || null,
      url: (formData.get("url") as string) || null,
    }, token);
  } catch (error) {
    return { error: messageFor(error, dict.supplies) };
  }

  revalidatePath(`/${catalog.slug}/supplies`);
  return { error: null, ok: true };
}
```

Two idioms are load-bearing and repeated everywhere: `redirect()` must
sit **outside** any `try`/`catch` because it throws `NEXT_REDIRECT`, and
extra arguments are bound first so the action still matches
`useActionState`'s `(prevState, formData)` signature.

```mermaid
sequenceDiagram
    autonumber
    actor Member
    participant Form as Client form
    participant Act as recordPurchaseAction
    participant Cookie as httpOnly cookie
    participant Api as lib/inventory.api.ts
    participant BE as FastAPI

    Member->>Form: "bought 100 rings for 85"
    Form->>Act: useActionState → formAction(FormData)
    Note over Form: isPending = true,<br/>button shows a spinner
    Act->>Cookie: cookies().get("piez_token")
    Cookie-->>Act: token
    Act->>Act: validate the fields it can
    Act->>Api: recordPurchase(catalogId, key, payload, token)
    Api->>BE: POST /catalogs/{id}/supplies/{key}/purchases

    alt backend rejects
        BE-->>Api: 422 {error:{code:"PURCHASE_URL_SCHEME"}}
        Api-->>Act: throw ApiError
        Act->>Act: messageFor(error, dict.supplies)
        Act-->>Form: { error: "The link must start with http or https." }
        Form-->>Member: localized Alert, form keeps its values
    else accepted
        BE-->>Api: 201 Purchase (with the new unit price)
        Act->>Act: revalidatePath("/{catalog}/supplies")
        Act-->>Form: { error: null, ok: true }
        Form-->>Member: the list re-renders with the new unit price
    end
```

The error path is the interesting one: the backend's `error.code` is the
contract, and each domain's `messageFor()` is the only place it becomes
human-readable text. Nothing in a component hard-codes an English
string.

## Session and route guarding

```ts
// actions/auth.action.ts
async function setSessionCookie(token: string): Promise<void> {
  (await cookies()).set(AUTH_COOKIE_NAME, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
}

/** Resolve the current user, deduped per request. */
export const getCurrentUser = cache(async (): Promise<CurrentUser | null> => {
  const token = (await cookies()).get(AUTH_COOKIE_NAME)?.value;
  if (!token) {
    return null;
  }
  try {
    return await fetchMe(token);
  } catch {
    return null;
  }
});
```

`getCurrentUser` is wrapped in React's `cache()` because the layout, the
nav and the page all call it — without it, `/auth/me` is fetched three
times per render.

`proxy.ts` redirects every route except `/login` to the login page when
there is no session, since nothing in the product is public. It is a
UX guard: the real check is repeated in the action and enforced by the backend (NFR-006).

## Downloads: never point the browser at the backend

The browser talks only to the frontend's own origin, and the download
endpoint needs a bearer token the browser cannot supply. Both problems
are solved the same way — a route handler on **this** origin that
injects the token and follows the redirect:

```ts
// app/api/download/[fileId]/route.ts
export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ fileId: string }> },
) {
  const { fileId } = await params;
  const token = (await cookies()).get(AUTH_COOKIE_NAME)?.value;

  const upstream = await fetch(`${apiBaseUrl()}/files/${fileId}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    redirect: "manual",
    cache: "no-store",
  });

  // The backend answers 302 with a short-lived signed URL (FR-168) —
  // an HMAC-signed /files/signed/… path for the local-disk store, or a
  // presigned S3 URL. Hand it to the browser; it expires on its own.
  const location = upstream.headers.get("location");
  if (upstream.status === 302 && location) {
    return NextResponse.redirect(location);
  }
  return NextResponse.json(await upstream.json(), { status: upstream.status });
}
```

A relative URL is also what makes `<a download>` work at all — browsers
ignore the attribute cross-origin.

Fonts and icons are relayed by `/api/assets/[id]`, which adds the
session's token; the URL carries `?v=<hash>`, so the browser caches each
file for good and a changed file is a new URL. The specimen browser's
`@font-face` rules are written per request from the font list.

Other inline assets (covers, gallery images) go through a
`next.config.ts` rewrite instead, so `<img>` and
`@font-face` see same-origin URLs:

```ts
async rewrites() {
  return [
    { source: "/media/:path*", destination: `${backendOrigin}/media/:path*` },
  ];
}
```

## Upload UI

The one place the frontend does real work. Uploads bypass server actions
— a 50 MB `.3mf` through a server action would buffer in the Next
process — and go to a route handler that streams to the backend, with
`XMLHttpRequest` on the client for progress events.

Progress, per-file status and the ingest summary come from the upload
response and the ingest job. An error names the file and the limit it
broke (NFR-015):

> `Pencil_PLA_5h45m.gcode.3mf` is 612 MB; the limit is 500 MB per file.

On a project of a GitHub-backed catalog the Files tab shows the
repository's text files read-only and an **Upload** area for printable
files, which go under `out/` by default (FR-050).

## Changes and releases

The project page shows the latest release. Beside its title, a selector
says which one it is and offers what is being tried, the earlier releases,
and all the changes (FR-341). The choice is in the address, `?change=17`
or `?release=1`, so it can be linked. Anything but the release carries a
band, **You are seeing #17, unreleased**, with **Release** and the way back
to the release.

- **Release** asks for notes and lists every change that goes in, and the
  neighbours with something unreleased (FR-342).
- The README editor has **Save** and **Save and release**. A price, an
  upload, a deletion or a saved slice makes a change, and the page moves to
  it with `useShowChange()`.
- An earlier change is read, sliced and printed, but not edited: **Go back
  to this change** makes a new one from it.
- Each file shows the change that last altered it, up to the one shown, as
  a link to that change (FR-343).
- An unreleased project is out of the grid, with a checkbox to include
  them, like the archived ones.

**Changes and releases** (FR-328 – FR-331) is a list, latest first, each
with its description, author, time, whether it came from the terminal or
the web, its releases with their notes, and the files it added, changed,
renamed and removed. A change opens to its files; text is read and compared
in the page, as escaped text like any other file, and the rest is
downloaded through a signed link.

Tokens are made in **Account → Access tokens**, which shows a token once,
with the `pz login` line to paste it into. The catalog's settings have
**Space**, for owners: choose what to purge, read the report, confirm.

A tab left open can be behind: saving a README sends the change it was
opened at, and `OUT_OF_DATE` is shown as "this project changed
meanwhile", with the text kept.

## Customizer

The form is `components/customizer/`, ported from the desktop app's
`web/components/model/customizer.tsx`: the same Basic/Advanced split,
`DEPENDENT_DEFAULTS`, `MULTI_FIELDS` rows and swatch pickers, driven by
the `customize_schema` the API returns. Generate posts to a server
action that starts a run and returns its id; the component then polls
the run every two seconds until it is `done` or `failed`, and shows the
3MF preview and download links of its files. Recent runs of the project
are listed underneath with who started them and from where (web or bot).

## Cost cards

The cost card (`components/costing/cost-card.tsx`) is fetched from
`/projects/{id}/cost` on the server, at the filament in the page's
`?filament=` parameter; the filament picker only rewrites that
parameter. Rows with `null` are not rendered (FR-144); rows expand to
their per-file, per-material and per-line breakdown (FR-143); the price
is an editable field that posts a `target_price` and renders the card
the API answers with, back-solved markup included (FR-142).

The pricing action does not revalidate the page: the API already
returns the repriced card, and re-rendering the whole project page
inside the action left the card's transition pending now and then.

A cost card depends on the catalog's current rates and purchases, so it
is never cached at the route level; editing a rate or recording a
purchase revalidates the catalog's paths.

## UI stack

- **Tailwind v4 is CSS-first** — there is no `tailwind.config.*`. The
  configuration is `postcss.config.mjs` plus `app/globals.css`, which
  imports Tailwind and then HeroUI styles, in that order, and defines
  the palette as CSS variables. Piezario's accent carries over from the
  desktop app: `#ea580c` light, `#fb923c` dark.
- **Dark mode via `next-themes`** with `attribute="data-theme"`, to
  interoperate with HeroUI's `[data-theme="dark"]`. `<html>` needs
  `suppressHydrationWarning`, and the toggle gates on a `mounted` flag.
- **HeroUI v3** uses compound dot notation (`Card.Header`,
  `Alert.Content`), `onPress` rather than `onClick`, and
  `isPending`/`isDisabled`. No provider is required beyond
  `Toast.Provider`.
- **No `next/image`.** Covers are user-supplied and served from our own
  origin through the `/media` rewrite; allow-listing hosts buys nothing
  here.

## Forms and validation

Server actions only, `useActionState` for state, HeroUI `isRequired`
for immediate feedback, re-validation in the action, and the backend as
the actual authority whose `error.code` maps to localized copy. No zod,
no react-hook-form.

Repeatable rows — supply lines, component lines, filament colors,
purchase history — are client components that serialize to a hidden JSON
field, parsed server-side in the action.

## i18n

Hand-rolled, no library. `en.ts` is the source of truth and exports
`export type Dictionary = typeof en`; `es.ts` is typed as `Dictionary`,
so a missing or extra key is a compile error. Server components call
`getServerI18n()`; client components call `useI18n()`. Component files
contain no literal user-facing strings.

Locale resolution: the user's `preferred_locale`, then an explicit
`piez_locale` cookie, then `Accept-Language`, then `es` (FR-201).

## Quality gates

`npx next typegen && npx tsc --noEmit` and `npm run build` in CI,
plus prettier and markdownlint via pre-commit. `next-env.d.ts` is
generated, not tracked, hence the `typegen` before `tsc`. There is no test runner on the frontend:
the logic worth testing lives in the backend, and the frontend's job is
to be a thin, typed projection of it.
