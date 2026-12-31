## 14. Starter code

These files work together as they are. Search, linking, help and languages are complete. The sign-out entry is a placeholder, permissions are a stub in `tree.tsx`, and the example keeps its data in memory.

```sh
npm init -y && npm pkg set type=module
npm i react react-dom @mantine/core @mantine/hooks @mantine/notifications mantine-datatable \
  @tabler/icons-react @fontsource/outfit @tanstack/react-query @tanstack/react-router \
  @dnd-kit/core @dnd-kit/sortable @dnd-kit/utilities \
  react-markdown remark-gfm rehype-slug github-slugger minisearch i18next react-i18next
npm i -D vite vitest jsdom eslint typescript-eslint eslint-plugin-i18next typescript @vitejs/plugin-react @types/react @types/react-dom
```

### Project files

→ `index.html`

→ `tsconfig.json`

→ `vite.config.ts`

### Theme

→ `src/app/themes.ts`

### Global CSS

→ `src/app.css`

### Start

→ `src/main.tsx`

### Languages

→ `src/i18n.ts`

→ `src/locales/en.json`

→ `src/locales/fr.json`

→ `src/locales/de.json`

→ `src/locales/it.json`

→ `src/i18n.test.ts`

→ `eslint.config.js`

→ `src/kit/format.ts`

### Page tree, routes and shell

→ `src/app/tree.tsx`

→ `src/app/router.tsx`

→ `src/app/Shell.tsx`

### Search and options

→ `src/kit/Option.tsx`

→ `src/app/Palette.tsx`

→ `src/app/tree.test.ts`

### Confirmation

→ `src/kit/Confirm.tsx`

### Editors: the stack and the window

→ `src/kit/EditorStack.tsx`

### Table

→ `src/kit/DataTable.tsx`

### Links between items

→ `src/kit/Links.tsx`

### Help: articles, reader and slide-out

The articles are Markdown files in `docs/guide/` beside `src/`. They are built into the app, so the help always fits the version. Links between them are normal relative links, so they work on GitHub too.

→ `docs/guide/index.md`

→ `docs/guide/getting-started.md`

→ `docs/guide/projects.md`

→ `docs/guide/personal-settings.md`

→ `docs/guide/people.md`

→ `src/help/topics.ts`

→ `src/help/docs.ts`

→ `src/help/HelpDoc.tsx`

→ `src/help/escape.ts`

→ `src/help/help.tsx`

→ `src/help/HelpPage.tsx`

→ `src/help/help.test.ts`

A server that delivers the built app must answer `/help/…` with `index.html`, like every other address of the app.

### Small parts

→ `src/kit/parts.tsx`

### Example: three kinds that link to each other

A project has ordered tasks, and a task has a person. This is the pattern for all linking: `registerEditor` for each kind, and `PickLink` or `LinkList` in the forms.

→ `src/app/data.ts`

### Shared list, form state and rules

→ `src/kit/ItemList.tsx`

→ `src/kit/useDraft.tsx`

→ `src/kit/rules.ts`

→ `docs/ui/components.md`

→ `src/kit/kit.test.ts`

### Example pages

→ `src/pages/Projects.tsx`

→ `src/pages/Tasks.tsx`

→ `src/pages/People.tsx`

→ `src/pages/Settings.tsx`

→ `src/pages/Dashboard.tsx`

### Taking more from Themis

The starter code is a shorter version of the original. If you have the Themis repository (Apache 2.0), these files of `web/src/` hold the rest. Replace the `themis` in `--themis-page`.

| File | Gives you | Tied to |
| --- | --- | --- |
| `kit/KtDataTable.tsx` | Report tables: pages, totals, CSV, bold and fixed rows | `lib/csv.ts`, `Nothing` in `brand/Brand.tsx` |
| `kit/KtFormState.tsx`, `KtFormTabs.module.css` | Editor tabs with changed and error marks, grouped tabs | `lib/problems.ts`, `KtEditorStack` |
| `kit/KtOrderedLinks.tsx`, `entities/forms/ui.tsx` | Links with an action per row, sections, "Add all" | `KtColorBadge` |
| `kit/KtTip.tsx`, `KtFullText.tsx` | Tooltips by touch, cut-off text in full | `lib/press.ts` |
| `kit/KtInput.tsx`, `lib/validate.ts` | Checked inputs and rules | `lib/problems.ts` |
| `entities/define.tsx` | List and editor of a kind from one declaration, for apps with many simple kinds | API shape, locks, help |
| `lib/useEditLock.ts`, `app/live.ts`, `lib/webUpdate.ts` | Edit locks, live updates, updating itself | Server support |

**Don't take** the Themis name, temple logo, hopping-family loader or background pictures. They are that product's brand and aren't covered by its code license. Use your own logo and Mantine's `dots` loader.
