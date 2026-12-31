## 10. Help

The app contains its own user guide. It is a set of Markdown files in the repository, written with the features, and people read it in two places: as a **reader** with its own page, and as **articles that slide out** beside what they are doing.

### Where it shows

| Place | What the person sees |
| --- | --- |
| **Sidebar › Help** | The reader, a page like any other. Last entry of the menu, question-mark icon |
| **Every page and tab** | **? Help** at the right of the title. The article about this tab slides out from the right |
| **Every editor and larger window** | **?** beside the ✕. The article about this editor, or its open tab, slides out over it |
| **Fields** | **(i)** after the label: one or two sentences, then **More in the help**, which slides out the article |
| **Search (Ctrl+K)** | Sections of the guide, after pages and items |
| **Sign-in** | **?** as well. The guide can be read signed out |

### The reader

```
┌ ← Back   🔍 Search the help ───────────────────────────────────────┐
│ FIRST STEPS          # Projects                       ON THIS PAGE │
│  Getting started     A project holds tasks in the     Create one   │
│ EVERY DAY            order they are done.             Tasks        │
│ ▌Projects            ## Create one                    Who sees it  │
│  People              1. Open **Projects** …                        │
└──── 230 px ──────────── up to 860 px ───────────────── 200 px ─────┘
```

- **Left: the bookmarks.** All articles in groups with small uppercase headings, the open one tinted. It stays in place while the text scrolls. It is made from the headings and links of `index.md`, so there is no second list to maintain.
- **Middle: the article**, set by Mantine's `Typography`: striped tables with a border, code blocks, notes and pictures.
- **Right: "On this page"**, the headings of the article, if there are more than two.
- **Search** goes through all text and shows hits as *Article › Section* with the first words. A hit opens at its heading.
- **On a phone**, and on every screen below 75em (1200 px), there is no room for the left column. A **Contents** button at the top then opens the same bookmark list in a drawer from the left, with the open article marked. Choosing one closes the drawer and shows the article from its start. The button must not just lead to the start page of the help.
- Below 88em (1408 px) the right column goes away.
- Every article and heading has an address: `/help/projects#tasks`.

### The slide-out

- A drawer from the right, `size="lg"`, over the page or editor with a light shade. The work below stays as it is and nothing typed is lost.
- It opens at the heading about what the person is doing, not at the top of the guide.
- Links between articles stay inside the drawer, with a back arrow. **New tab** opens the same place in the reader.
- Escape closes the drawer only, not the editor under it. Ctrl+click on any **?** opens the reader in a tab.

### Which article belongs where

One file, `src/help/topics.ts`, names an article and heading for every page tab, editor and editor tab. A test fails if one is missing, a link or heading is dead, or an article isn't in the contents. So help can't be forgotten when something is added.

### Writing articles

- One article per page or subject in `docs/guide/`, named after it: `projects.md`. `index.md` is the contents.
- Start with one or two sentences that say what the thing is for. Then a heading per tab or task, because those are the places the **?** opens.
- Use numbered steps for tasks, a table for choices, **bold** for words on the screen. Link to other articles instead of repeating them.
- `> **Example:** …` becomes a blue note and `> **Warning:** …` an orange one.
- Pictures are real screenshots of the app with made-up data, in `docs/guide/images/`. A click enlarges them.
- Change the article in the same commit as the feature.

### Not like this

| Wrong | Right |
| --- | --- |
| A link to a README, wiki or website | The guide inside the app |
| One long help page or FAQ | An article per subject, with contents and search |
| Raw or unstyled Markdown | Rendered with the app's own type, tables and notes |
| Help that leaves the page or editor | The drawer over it |
| The **?** opens the start of the help | It opens at the heading about this tab |
| **Contents** on a phone that goes to a start page | It opens the bookmark list |
| Only tooltips | (i) for one field, articles for how things work |
| Help texts written into components | Markdown files, linked from `topics.ts` |
