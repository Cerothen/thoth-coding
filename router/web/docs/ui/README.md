## Start here

The rules for every UI task. They are short on purpose; open another section only when the table says so.

### 1. Plan, then build

Before the first line of code for a page, kind or feature, write a plan of about ten lines and show it: the kinds and how they link, the pages and tabs, the options, and **for each part the component that does it**. How: [Planning and reuse](16-planning-and-reuse.md#16-planning-and-reuse).

### 2. Reuse

1. Look in `docs/ui/components.md`. If something there does the job, use it.
2. If it nearly does, add a prop to it. Don't copy it.
3. If nothing does, put it together from existing parts in the page.
4. The second time the same thing is needed, move it to `src/kit/`, add its line to `components.md` and use it in both places.

### 3. Always

- Required in every app, not suggestions: the map and Ctrl+K search, linking items inside editors, Help, and four languages (en, fr, de, it).
- One list and one editor per kind. Editors open over the page and stack.
- One filled button per area. Colours, sizes and corners only from the theme.
- No text in the code: keys in all four catalogues, in the same edit.
- A new page, tab, field or kind goes on the map (`src/app/tree.tsx`) and gets its help article in the same commit.
- Same functions at 390 px. Unsaved changes and deletes ask first.
- `npx tsc --noEmit && npx eslint src && npx vitest run` pass. They check most of the above, so don't check it by reading.

### 4. Read only what the task needs

| Task | Read in `docs/ui/` |
| --- | --- |
| Any | `components.md` |
| Plan a feature or an app | [16](16-planning-and-reuse.md#16-planning-and-reuse), [13](13-recipes.md#13-recipes) |
| Page, tab, menu, map, Ctrl+K | [5](05-app-shell-and-navigation.md#5-app-shell-and-navigation) |
| List or report | [7](07-lists.md#7-lists) |
| Editor or form | [8](08-editors-and-forms.md#8-editors-and-forms) |
| A field that points to another item | [9](09-linking-items.md#9-linking-items) |
| Help, (i), articles | [10](10-help.md#10-help) |
| Messages, confirmation, tooltips | [11](11-feedback.md#11-feedback) |
| Texts, languages, data, access | [12](12-behaviour-and-wording.md#12-behaviour-and-wording) |
| Something new to look at | [3](03-colour.md#3-colour), [4](04-type-space-and-shape.md#4-type-space-and-shape), [6](06-buttons-badges-and-icons.md#6-buttons-badges-and-icons) |
| Choosing a library, starting an app | [1](01-character.md#1-character), [2](02-stack.md#2-stack), [14](14-starter-code.md#14-starter-code) |
| Finishing | [15](15-checklist.md#15-checklist) |

- Don't read all sections, and don't read one again that you still have.
- Don't open `src/kit/`, `src/help/` or the catalogues to learn how to use them. `components.md` has the call; `src/pages/Tasks.tsx` is the shortest complete example of a kind.
- Search for a name and read the lines around it instead of whole files. Edit lines instead of writing files anew.
