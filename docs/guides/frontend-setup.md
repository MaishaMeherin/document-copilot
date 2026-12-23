# Frontend setup

This project uses a Vite + React SPA because the frontend is an internal tool that mainly needs fast iteration, authenticated app flows, and a clean connection to the FastAPI backend. We do not need the extra server-rendering, SEO, or full-stack routing features that Next.js is optimized for.

## Init (from an empty `frontend/`)

Tested with Node 22 and pnpm 12 on macOS. Run the steps in order: shadcn refuses to start until Tailwind and the `@/*` alias (steps 3 and 4) are in place.

### 1. Scaffold

```bash
cd frontend
pnpm create vite . --template react-ts --no-interactive
echo ".env" >> .gitignore
```

`--no-interactive` stops Vite from installing packages before the rule in step 2 exists.

### 2. Install packages

This blocks package versions published less than 7 days ago, in case a release turns out to be malicious. The setting must be in `pnpm-workspace.yaml`; pnpm ignores it in `.npmrc`.

```bash
echo "minimumReleaseAge: 10080" > pnpm-workspace.yaml
npm pkg delete dependencies devDependencies
pnpm add react react-dom react-router-dom @supabase/supabase-js
pnpm add -D vite typescript @vitejs/plugin-react oxlint @types/node @types/react @types/react-dom tailwindcss @tailwindcss/vite
```

Vite's template often asks for versions newer than 7 days, which the rule rejects. Deleting its lists and adding the packages by name lets pnpm pick versions that are old enough. If a later Vite template lists other packages in `package.json`, add those too.

### 3. Turn on Tailwind and the `@` alias in Vite

Installing Tailwind only downloads it. These files make Vite use it. Both commands replace the template's version of the file.

```bash
cat > vite.config.ts <<'EOF'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': `${import.meta.dirname}/src` },
  },
})
EOF
echo '@import "tailwindcss";' > src/index.css
```

The starter page looks partly unstyled after this. That is expected.

### 4. Define the `@` alias for TypeScript

It goes in two files: shadcn reads `tsconfig.json`, and `tsc` reads `tsconfig.app.json`.

```bash
cat > tsconfig.json <<'EOF'
{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ],
  // The shadcn CLI reads the alias here; tsc reads it from tsconfig.app.json.
  "compilerOptions": {
    "paths": { "@/*": ["./src/*"] }
  }
}
EOF
perl -0pi -e 's|"compilerOptions": \{|"compilerOptions": {\n    "paths": { "\@/*": ["./src/*"] },|' tsconfig.app.json
```

### 5. Set up shadcn

```bash
pnpm dlx shadcn@latest init -t vite -b radix -p nova
```

Then run the checks below. Lint gives one harmless warning about shadcn's own `button.tsx`.

### 6. Add the AI SDK (chat apps only)

```bash
pnpm add ai @ai-sdk/react
```

pnpm may say `ai` has skills awaiting approval. Those are optional instructions for coding agents; the app works without them.

### If something fails

| Error | Cause |
| --- | --- |
| `Validating Tailwind CSS` fails | Step 3 is missing. The message says Tailwind is not installed even when it is |
| `Validating import alias` fails | Step 4 is missing |
| `ERR_PNPM_MINIMUM_RELEASE_AGE_VIOLATION` | `package.json` or the lockfile asks for a version that is too new. Run `pnpm clean --lockfile`, then add the named packages again without a version |

## Run

```bash
cd frontend
pnpm install
pnpm dev
```

## Check

```bash
pnpm tsc -b
pnpm lint
```

Use `tsc -b`, not `tsc --noEmit`: the root `tsconfig.json` only points to other configs, so `--noEmit` alone checks no files and always passes.
