## 2. Stack

| Job | Library |
| --- | --- |
| Build, language | Vite, TypeScript (strict), React 19 |
| Components | Mantine 9 (`@mantine/core`, `hooks`, `notifications`) |
| Tables | `mantine-datatable` 9 |
| Icons | `@tabler/icons-react`, outline style only |
| Server data | `@tanstack/react-query` |
| Routing | `@tanstack/react-router` |
| Help reader | `react-markdown`, `remark-gfm`, `rehype-slug`, `github-slugger`, `minisearch` (search) |
| Drag to reorder | `@dnd-kit/core`, `sortable`, `utilities` |
| Heading font | Outfit SemiBold (`@fontsource/outfit`, SIL Open Font License) |
| Languages | `i18next`, `react-i18next`, `eslint-plugin-i18next` |
| Text rules, installable app | `validator`, `vite-plugin-pwa` |

Wrap Mantine once in a `kit/` folder and build pages from the kit. Styling comes from the theme and Mantine's props; the whole app needs only a few small CSS files.

On another framework, keep sections 3 to 11 and rebuild the components from their descriptions.
