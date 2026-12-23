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
pnpm build
```

There are no automated frontend tests; check changes in the browser. Lint gives three harmless warnings about shadcn's own files (`button.tsx`, `sidebar.tsx`, `use-mobile.ts`).

## Add a component or package

```bash
pnpm dlx shadcn@latest add <name>   # UI components, saved in src/components/ui/
pnpm add <package>
```

pnpm refuses versions published less than 7 days ago (`minimumReleaseAge` in `pnpm-workspace.yaml`). Read the dependency policy in [CLAUDE.md](CLAUDE.md) before adding a package.

How the project was set up from scratch is in the [setup guide](../docs/guides/frontend-setup.md).
