## 8. Editors and forms

### The window

- Opens over the page, 80vh high (the full screen on a phone). Header and footer stay; only the middle scrolls.
- **Header:** back arrow if it lies on another editor, the path of open editors, the title (the item's name), help, close.
- **Footer:** extra actions on the left, **Cancel** and **Save** on the right. Save is disabled until something changed.
- A click outside doesn't close it. Escape, ✕, Cancel and the browser's back button do, and all of them ask when there are unsaved changes.
- Editors stack, up to eight deep. Each has an entry in the browser's history, so Back closes the top one.

### Tabs

- A short form is one page. A longer one has tabs; the first is **General** with name, colour, note and what hardly changes.
- A new item opens on General. A saved item opens on the tab after it, because that is what people come back for.
- A tab with unsaved changes is tinted in the main colour. A tab with an error is red with an icon. Both also say so to screen readers.
- Too many tabs: put related ones behind one main tab, which shows a second, underlined row inside. Tab rows scroll sideways and never wrap.

### Fields

- Label above, then the field, then the hint, then the error. A hint above the field would push it out of line with its neighbours.
- Two columns from 48em (`SimpleGrid cols={{ base: 1, sm: 2 }}`), one below.
- Group related fields in a `Fieldset` with its title on the border.
- **(i)** after a label opens a bubble with one or two sentences and a link to the help. Give one to every field whose effect isn't obvious. Hints that matter before typing are shown all the time.
- Choose the control by the question:

| Question | Control |
| --- | --- |
| On or off, takes effect as a setting | `Switch` |
| Part of a form, or several of many | `Checkbox` |
| 2 to 4 short choices | `SegmentedControl` |
| More choices | `Select`, searchable |
| Which of these people or things, on a dashboard | `Chip` |
| A number | `NumberInput` with its unit as suffix; for percentages a slider beside it |
| One existing item | `PickLink`, see [section 9](09-linking-items.md#9-linking-items) |
| Several existing items | `LinkList`, see [section 9](09-linking-items.md#9-linking-items) |

- **A setting that can be left to a default** has `Unset | Set` beside its name. While unset, the field is greyed out and a line says which value applies.

### Checking

1. While typing, nothing is marked.
2. On leaving a field, what is wrong shows at that field. Empty required fields are not marked yet.
3. On Save, everything is checked. The window goes to the first tab with an error, and a red notification titled "Not saved yet" lists up to five things to do.
4. An error goes away as soon as its field changes.
5. The server checks again. Its field errors (path and code) appear at the same fields in the same way.

Error text says what to do: "Enter an email address such as name@example.com."

### Two people at once (optional)

An editor takes a lock. If somebody else has it, the form is read-only with a yellow note: "Alex is editing this until 14:20. You can read it but not change it." If your own lock runs out, an orange note offers to take it again. Lists show who is editing.
