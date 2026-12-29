---
name: react-vite
description: Create or change React + Vite web apps - project setup, components, state, styling, dev server, build.
triggers: [react, vite, jsx, tsx]
---
# React + Vite

## New project
- `npm create vite@latest <name> -- --template react-ts` (or `react` for plain JS), then `npm install`.
  Non-interactive flags only. Start the dev server with `npm run dev` in the background and check its output.
- Structure: `src/components/` (one component per file, PascalCase), `src/hooks/`, `src/lib/` (pure helpers),
  `src/App.tsx` composes them. Assets in `src/assets/` or `public/`.

## Components and state
- Function components + hooks. Keep state as low as possible; lift it only when siblings need it.
  Derived values are computed, not stored. `useEffect` only for real side effects, with complete dependencies.
- Lists need stable `key`s (ids, not indexes). Forms: controlled inputs, validation messages next to the field.
- Persist small settings in `localStorage` behind a tiny hook; fetch data in one place with loading and error states.

## Styling
- Modern and polished by default: a consistent spacing scale, readable font sizes, responsive layout (flex/grid),
  visible focus styles, dark mode with `prefers-color-scheme` when it makes sense. Use the project's CSS approach
  (CSS modules, Tailwind, plain CSS) - don't add a second one.

## Finish
- `npm run build` must pass with no type errors. Fix console errors and warnings you can see.
- Tell the user the URL of the dev server and how to build.
