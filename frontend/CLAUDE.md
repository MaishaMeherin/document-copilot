# Frontend — agent notes

This is the React SPA for Document Copilot. Read [../CLAUDE.md](../CLAUDE.md) first — universal building rules live there. This file adds frontend-specific conventions.

## Stack

- **Plain React SPA** (Vite + TypeScript, strict). **Not Next.js** — do not suggest Next, SSR, server components, or file-based routing.
- **Tailwind CSS** for styling. No CSS modules, styled-components, Emotion, or `.module.css` files for component styles. Global theme tokens live in `src/index.css`, and so do the styles of the elements that an answer's markdown gives (`.answer`, `.table`), because those cannot have classes of their own.
- **shadcn/ui** for UI primitives. Add components with `pnpm dlx shadcn@latest add <name>` — don't hand-roll what shadcn already ships.
- **`react-markdown` with `remark-gfm`** for the text of answers, only in `src/components/chat/markdown.tsx`. Never turn on HTML in it.
- **React Router** for routing.
- **`@supabase/supabase-js`** for auth (email only — no Google sign-in, no SSO providers).

## Package manager

**`pnpm` only.** Do not use `npm install` or `yarn add`. The lockfile is `pnpm-lock.yaml`. If you see `package-lock.json` or `yarn.lock` appear, that's a bug — delete it.

**Minimum release age: 7 days.** Configured in `pnpm-workspace.yaml` (`minimumReleaseAge: 10080` minutes); pnpm ignores this setting in `.npmrc`. pnpm will refuse to install any package version published less than 7 days ago. This defends against typosquat / compromised-release attacks where a malicious version of a popular package goes live and gets pulled within hours.

If a fresh package is genuinely required (e.g. urgent security fix in a dep we already use), override per-install and justify in the commit message — don't lower the global threshold.

## Dependency policy

See universal policy in [../CLAUDE.md](../CLAUDE.md). Frontend-specific:

- **HTTP:** use the native `fetch` API through a thin client in `src/lib/http.ts` and the `api` singleton in `src/lib/api.ts`. **No axios, ky, got, superagent, redaxios.**
- **Dates:** use native `Date` and `Intl.DateTimeFormat`. No moment, dayjs, date-fns unless genuinely needed.
- **Utilities:** use native `Array` / `Object` / `Map` methods. No lodash, ramda.
- **State:** `useState` / `useReducer` / `useContext` first. Only reach for external state libraries when the pain is real.
- **Forms:** native `<form>` + `FormData` first.
- **Validation:** only add a schema library when we actually need runtime validation at boundaries.
- **UI components:** shadcn primitives via `pnpm dlx shadcn@latest add <name>`. Don't hand-roll what shadcn already ships.

Before adding a package, check:

1. Is there a native browser or TS/JS API that does this?
2. Does shadcn/ui already cover it?
3. Is it small, well-maintained, and worth the maintenance cost?

If yes to (3), add it — but flag the decision in the commit message.

## Layout

```text
frontend/
├── src/
│   ├── components/        # App components. shadcn primitives under components/ui/
│   ├── lib/               # Framework-agnostic helpers (http, api, auth, supabase, env)
│   ├── pages/             # Route-level components
│   ├── fonts/             # Both fonts, with their licences
│   ├── App.tsx            # Router
│   ├── main.tsx
│   └── index.css          # Tailwind directives + global theme tokens
├── e2e/                   # Playwright tests, with a fake backend and recorded replies
├── index.html
├── playwright.config.ts
├── vite.config.ts
├── tsconfig.json
└── package.json
```

Keep imports consistent with the `@/*` alias (e.g. `@/lib/api`, `@/components/ui/button`).

## Code style (frontend-specific)

- **TypeScript strict.** No `any` unless there's no alternative; prefer `unknown` and narrow.
- **Small, composable functions and components** over clever abstractions. Three similar lines > a premature generic.
- **One component = one file.** Components stay small enough to fit on one screen.
- **Tailwind classes inline.** No CSS modules, styled-components, Emotion, or `.module.css` for component styles. Global tokens live in `src/index.css`.

## Look

- Use the theme's colours, and no others. Text needs a contrast of at least 4.5 to 1.
- **Amber (`open`) only marks the source that is open.** Never use it for a button, a warning or decoration.
- `font-serif` is for what the user reads (answers and passages), and the default font for everything else.

## Configuration

- All env reads go through a single `src/lib/env.ts` module that validates required vars at boot. Never read `import.meta.env.X` directly in components.
- Env vars are prefixed `VITE_` (Vite convention). Anything not prefixed is not exposed to the client.

## Backend integration

- Talks to a separate Python backend over JSON. URL comes from `VITE_API_BASE_URL`.
- Call the backend through the named functions in `api` from `@/lib/api` (e.g. `api.listThreads()`); add one there for each new endpoint. They use `request` from `@/lib/http`, which handles base URL, JSON, Supabase bearer token, timeouts, and typed `ApiError`s (including the `isNetworkError` flag that distinguishes CORS/network from HTTP errors). Chat streaming goes through `useChat`, which calls `fetchAsUser` from the same file, so it has the same token and errors. `describeError` in `@/lib/chat` turns a failed question into a message for the user.
- Auth is Supabase email. The bearer token is injected automatically via the `api` client; never thread tokens through component props.

## Testing

**Playwright only**, in `e2e/`, for what the user does and sees in the chat (decided by the user on 2026-12-24; before that there were no frontend tests). The tests use a small fake backend and a made-up session, and never Groq, the database or a real sign-in. No unit test runner such as vitest: correctness for shared logic comes from keeping it simple and well-typed.

Also look at every changed screen in the browser with the `ui-review` skill, and run `pnpm tsc -b` and `pnpm lint`. There is no phone layout: check at 1024, 1280 and 1440 pixels. How screens are built is in the [chat plan](../docs/plans/chat.md#how-the-screens-are-built).

## Anti-patterns (rejected)

- Reading `import.meta.env.X` directly outside `lib/env.ts`.
- Importing an HTTP library when `fetch` would do.
- Mixing client state libraries (Zustand + Jotai + Redux) for one project.
- `any` annotations to silence the type-checker.
- Custom CSS files / styled-components alongside Tailwind.
- Re-implementing a shadcn primitive by hand.
- Reaching for Next.js, SSR, or any framework that requires a Node server in front of the SPA.
