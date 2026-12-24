# Document Copilot frontend

React single-page app built with Vite and TypeScript. Requires Node 22+ and [pnpm](https://pnpm.io/). Run every command from `frontend/`.

## Set up

```bash
pnpm install
cp .env.example .env   # first time only, then fill in every value
```

Only public values belong in `.env`: everything prefixed `VITE_` is visible in the browser. Never put the Supabase service role key there.

## Run

```bash
pnpm dev
```

Opens at http://localhost:5173. The backend must also be running (see the [backend README](../backend/README.md)), and its `ALLOWED_ORIGINS` must include that address.

Press `Ctrl+C` to stop. Vite allows one dev server per project.

## Check

```bash
pnpm tsc -b
pnpm lint
pnpm test
pnpm build
```

`pnpm test` runs the Playwright tests in `e2e/` in the Chrome that is installed. They need no backend, Groq, database or sign-in: `e2e/fake-backend.ts` plays back replies that were [recorded from the real backend](../backend/README.md#run-without-groq). To see one run, use `pnpm test --headed -g "part of its name"`.

To try the chat by hand without using up Groq's limit, start the [backend without Groq](../backend/README.md#run-without-groq).

Lint gives three harmless warnings about shadcn's own files (`button.tsx`, `sidebar.tsx`, `use-mobile.ts`).

## Where things are

| Part of the chat | File in `src/` |
| --- | --- |
| Conversation, scrolling, and which source is open | `components/chat/conversation.tsx` |
| A question without an answer, and trying again | `lib/chat.ts` |
| Example questions | `components/chat/examples.tsx` |
| One answer, with its sources, calculations and note | `components/chat/message.tsx` |
| Tables, lists, headings and bold text | `components/chat/markdown.tsx` |
| Numbers in the text, with their previews | `components/chat/citation.tsx`, `lib/citations.ts` |
| The panel with the filing's own words | `components/chat/source-panel.tsx`, `components/chat/passage.tsx` |
| The edges that make both side panels wider or narrower | `components/chat/resize-handle.tsx`, `lib/use-panel-width.ts` |
| What the backend sends with an answer | `lib/message.ts` |
| Colours, fonts, and how answers and tables look | `index.css`, `fonts/` |

The fonts are Source Serif 4 for answers and passages, and Atkinson Hyperlegible Next for the rest. Their licences are next to them.

## Add a component or package

```bash
pnpm dlx shadcn@latest add <name>   # UI components, saved in src/components/ui/
pnpm add <package>
```

pnpm refuses versions published less than 7 days ago (`minimumReleaseAge` in `pnpm-workspace.yaml`). Read the dependency policy in [CLAUDE.md](CLAUDE.md) before adding a package.

How the project was set up from scratch is in the [setup guide](../docs/guides/frontend-setup.md).
