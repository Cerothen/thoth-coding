## 9. Linking items

Items refer to each other: a project has tasks, a task has a person. **A person can open, create and link any of them without leaving the editor they are in.** Editors lie on top of each other, and closing one brings back the one below exactly as it was, with everything typed so far.

```
Projects (page)
└─ Editor: Garden plan                       tab, half-filled form
   └─ Link ▾ › Create new…  → Editor: New task           on top
      └─ Person: + New      → Editor: New person         on top
         Save → person is saved, window closes, and is chosen in the task
      Save → task is saved, window closes, and is linked in the project
   Garden plan is as it was, plus the new task. Not saved until its own Save.
```

### What must happen

1. **Open in place.** A click on a linked item's name opens that item's normal editor on top. It is the same editor as from its own list, never a smaller copy.
2. **Create in place.** Everywhere an item can be linked, a new one can be made. After Save it is linked by itself.
3. **Return exactly.** The editor below stays mounted. Its values, tab and scroll position don't change.
4. **Each editor saves only itself.** Saving the task doesn't save the project. The new link is an unsaved change of the project.
5. **Show the way.** From the second editor on, the header has a back arrow and the path: `Garden plan › Plant trees › Sam`.
6. **Any depth.** Any editor can open any other, up to eight. Back, Escape, Cancel and ✕ close one level and ask first if it has unsaved changes.

### The three link controls

| Control | For | Looks like |
| --- | --- | --- |
| `PickLink` | one item | Select, then a pencil that opens the chosen item, then a tonal **+ New** |
| `LinkList` | several items | **+ Link ▾** above the rows. Its menu lists what isn't linked yet and ends with a line and **+ Create new…** |
| `UsedBy` | the other direction | A count in a list's *Used by* column. A click lists the items that use this one, grouped by kind; each opens |

**A row of a `LinkList`** is a bordered box: drag handle, position number, colour dot, name (opens the item), a hint, further fields of the link, up, down, remove.

- Handle, number and arrows are there only if the order matters. Otherwise the rows are sorted by name.
- Dragging works by mouse, touch (after 180 ms) and keyboard, and the arrows do the same.
- **+ Link ▾** stays above the rows, so it doesn't move away as the list grows. With more than 8 choices its menu has a search box.
- ✕ removes the link, not the item, so it doesn't ask. Deleting an item happens in its own list and says what it is removed from.
- Without permission to make an item, *Create new…* and *+ New* aren't shown.

### Not like this

| Wrong | Right |
| --- | --- |
| A link that goes to another page | Opens the editor on top |
| "Go to Tasks and create one first" | *Create new…* in the menu |
| A small extra form for new items inside the parent | The item's normal editor |
| A multi-select with chips for linked items | `LinkList`, whose rows can be opened |
| Replacing the window's content with the other item | A new window on top, the old one kept |
| An expanding tree or accordion of nested forms | Stacked editors |
| Copying the linked item's fields into the parent | One item, linked by id |
