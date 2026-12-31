# Components

Look here before writing one, and open a source file only to change it. A test fails if something in `src/kit` is missing here. One line each: what it is for, then how it is used.

| Need | Use |
| --- | --- |
| List page of a kind, with New, open, delete, *Used by*, changing several | `ItemList` `<ItemList kind rows id columns uses? onDelete? keep? actions? quick? bulkEditor? bulk? extras? />`; `mayCreate={false}` if items come from elsewhere |
| Any other table | `DataTable` `<DataTable rows id columns onOpen? actions? quick? bulk? onBulkDelete? sort? />`; `report="name"` gives pages, totals and a CSV file. A column: `key, title, value, render?, filter?: 'text' \| 'select', card?: 'title' \| 'badge' \| 'line', total?, noSort?` |
| Form state, checks, saving and messages of an editor | `useDraft` `const { d, set, text, error, window } = useDraft(props, first, { title, check?, save, savedId? })`; `text('name')` goes into a text field, `window` into `EditorWindow`. A `save` that answers with a job shows its window |
| Editor window with header, path, help, Save | `EditorWindow` `<EditorWindow {...window} tab? footer?>`; without `onSave` it only shows something and has just Close |
| Make an editor known to all others | `registerEditor` `registerEditor('task', TaskEditor)`; `editorKinds` lists them |
| A window over the page that isn't an editor: a log, the terminal, changing several items | `registerWindow` `registerWindow('chat', ChatWindow, true)`, opened like an editor; `windowNames` lists them; `true` makes it wide |
| Tabs of a longer editor | `FormTabs` `<FormTabs tabs={[{ id, label, changed?, wrong?, body }]} first? />` |
| Open an editor from anywhere | `useEditor` `useEditor().open('task', id)`; `null` as id makes a new one |
| Holds the open editors (once, in the shell) | `EditorStack` |
| Field for one linked item | `PickLink` `<PickLink kind label value onChange options free? />`; `free` allows other names too |
| Several linked items | `LinkList` `<LinkList kind value onChange options ordered? extra? />` |
| Where an item is used | `UsedBy` `<UsedBy uses={usesOf(kind, id)} />` |
| Question before deleting or losing something | `useConfirm` `if (await confirm({ title, body, list?, confirmLabel, danger? }))`; `ConfirmProvider` once, in the shell |
| Mark a setting or field for Ctrl+K | `Option` `<Option id="color">…</Option>`, the id also in `tree.tsx`; `WantedOption` carries the one to show |
| (i) on a field | `info` of `src/help/help.tsx`: `<TextInput {...info('email', t('f.email'))} />` |
| **?** that opens an article | `HelpLink` of `src/help/help.tsx`: `<HelpLink to="projects.md#tasks" />` |
| Dates and numbers | `useFormat` `const { date, dateTime, number, short, money, seconds, bytes, relative } = useFormat()` |
| Give a text as a file | `download(name, text)`: `download` |
| An item's colour | `ColorDot` |
| Share of a whole | `Bar` `<Bar parts={[{ value, color }]} full label />` |
| Label left, value right, in a card | `Line` `<Line label={t('…')}>value</Line>` |
| Name with a dimmed line below | `TwoLines` `<TwoLines note={…}>name</TwoLines>` |
| What a page or tab is for, above it | `Lead` `<Lead text={t('…')} />` |
| Text of the catalogue with `code` and **bold** | `Rich` `<Rich text={t('…')} />` |
| Loading, or why it failed | `Wait` `<Wait error={q.error} />`; for a whole window `WaitWindow` |
| Saying that it worked, or that it didn't | `done`, `failed`; both at once `attempt(() => api(…), t('common.saved'))` |
| One call for each of several items | `eachOf(names, call)`; `nameList` shortens a long list of names |
| The original message of a program | `Details` `<Details text={error} />`: folded, with a copy button. Our own sentence stands before it |
| Copy to the clipboard | `copy(text)` |
| Text as a program wrote it | `Pre`; output that grows `LogBox`; the lines of an event stream `useLines` `const { text, live } = useLines(path)` |
| Several lines in the font of code | `CodeArea` |
| Link that opens a tab | `OutLink` |
| Run a thoth command and show it | `runJob(editor.open, { action }, whenDone?)`; `showJob` for one that was started already; `jobTitle` names its window |

**Straight from Mantine:** buttons, text fields, `Select`, `Switch`, `Checkbox`, `SegmentedControl`, `Card`, `Fieldset`, `Stack`, `Group`, `SimpleGrid`, `Alert`, `Badge`, `Tabs`, `Menu`. **Not in pages:** `Modal`, `Drawer`, `Table`, `MultiSelect`, `TagsInput`; ESLint refuses them there.
