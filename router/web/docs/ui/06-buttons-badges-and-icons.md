## 6. Buttons, badges and icons

| Kind | Mantine | Use for |
| --- | --- | --- |
| Filled | `<Button>` | The one thing this page or window is for: New…, Save, Approve |
| Tonal | `variant="light"` | Other useful actions: Open, Edit, Add row, bulk actions |
| Outlined | `variant="default"` | The way out or the neutral choice: Cancel, Deny |
| Text | `variant="subtle"` | Quiet actions on cards, Help, Clear |
| Danger | `color="red"` | Filled in a confirmation, `light` or `subtle` elsewhere |

- One filled button per area. If two compete, one of them is tonal.
- Sizes: normal at the top of a page and in window footers, `compact-sm` in tables and rows, `compact-xs` on cards.
- An icon on the left (14 or 16 px) helps on *New* and on row actions. *Save* and *Cancel* have none.
- Icon-only buttons are `ActionIcon variant="subtle"` with an `aria-label`. Use them only for well-known signs: close, back, search, more (⋮), help, remove, up, down.
- Icon sizes: 14 in small buttons and menus, 16 in buttons and rows, 18 in the sidebar and header.
- A button that is working shows `loading`. A button that can't work now is disabled, and its `title` or a line below says why.

**Badges** state a condition: `variant="light"` in a colour from [Meaning](03-colour.md#meaning). One word if possible. If the word needs explaining, the badge has a tooltip. Use gray, `size="sm"`, `tt="none"` for small facts such as a type.

**Bars:** an 8 px bar under a number shows a share of a whole. It always has the same fact in words, as text or label. Don't use charts where a number with a bar does the job.
