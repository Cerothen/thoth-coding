## 5. App shell and navigation

```
┌──────────────────────────────────────────────────────────┐
│ logo + name      Page › Tab                    🔍  (A)   │ 52 px
├────────────┬─────────────────────────────────────────────┤
│ Dashboard  │ Page title                          ? Help  │
│ Projects   │ Tab  Tab  Tab                               │
│ RULES      │ ┌─────────────────────────────────────────┐ │
│ Templates  │ │ cards, or one table                     │ │
│ Settings   │ └─────────────────────────────────────────┘ │
│ Help       │                                             │
└────────────┴─────────────────────────────────────────────┘
   230 px
```

- **Three levels only:** sidebar page, tab, card. Anything deeper is an editor window.
- **One map declares it all**, see [The map](05-app-shell-and-navigation.md#the-map).
- **Sidebar:** groups of pages, some with a small uppercase dimmed heading. Icon 18 px, active entry tinted, corners 10 px. Order: daily work first, rules and setup next, reports, settings and help last.
- **Header:** logo and name (hidden on phones), breadcrumbs, then search and the account menu. Nothing else.
- **Account menu:** the person's initial. Leads to personal settings (name, language, theme, time zone, notifications, password, sessions), "Install app" and "Sign out".
- **Every tab has an address** (`/page/tab`). A link such as `?open=project:ID` opens that item's editor, for use in notifications.
- **What a person may not see isn't shown.** Hide pages, tabs and buttons they have no permission for instead of disabling them.
- **Browser title:** tab, page, app name, joined with " · ".

### The map

One file, `src/app/tree.tsx`, names everything a person can reach: **sidebar group › page › tab › option**, and for each kind of item the **options in its editor**. Each entry has a label key and the permission it needs.

- Sidebar, tabs, breadcrumbs, browser title and the palette are all made from this map. Nothing is listed a second time.
- An **option** is one setting or field. `<Option id="language">` marks its place on the page. A test fails if an option is on a page but not on the map, or the other way round.
- A new page, tab, setting or field goes on the map in the same commit.

### Search and commands (Ctrl+K)

The magnifier in the header and Ctrl+K (⌘K) open one box that finds everything on the map. On a phone the magnifier is the way in, so it is always in the header.

| It finds | Shown as | Enter does |
| --- | --- | --- |
| Pages and tabs | *Personal*, below it *Settings* | Goes there |
| Options on a page | *Theme*, below it *Settings › Personal* | Goes there, scrolls to the option, puts the focus in it and lights it up for a moment |
| Options in an editor | *Color*, below it *In each of: Projects* | Asks **In which one?**, then opens that item's editor at the option |
| Items by name | *Garden plan*, below it *Projects* | Opens its editor over the current page |
| Commands | *New project* with a plus | Opens a new editor |
| Help | *Tasks*, below it *Help › Projects* | Slides out the article at that heading |

- Names that start with the text come first, then names with a word that does, then the rest. The (i) text of an option is searched too, so "dot" finds *Color*. Accents and capitals don't matter.
- With nothing typed it lists the pages and the commands.
- Up, down and Enter work, and so do clicks. Escape closes it.
- It works in the person's language and shows only what they may open.
- Wrong: a search that covers only the current list, only page names, or that ends on a page where the person has to look for the option again.

**Dashboard**, top to bottom: warnings that need action, quick actions, count tiles that open their page, getting started (only while the app is empty), what waits for an answer (only if there is something), what is going on right now. A card without content isn't shown.
