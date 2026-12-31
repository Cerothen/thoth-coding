## 4. Type, space and shape

| Element | Setting |
| --- | --- |
| Headings, window titles | Outfit 600 |
| Everything else | System font: `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif` |
| Page title | `Title order={2}` |
| Window title | `Title order={4}` |
| Card title | `Title order={5}`, `mb="xs"` |
| Body, table, form text | `size="sm"` (14 px) |
| Hints, details, captions | `size="xs"` (12 px), `c="dimmed"` |
| Button labels | weight 600 |
| Names of things in cards | weight 600 |
| Field labels | weight 500 |

**Space** uses Mantine's scale: `xs` 10, `sm` 12, `md` 16, `lg` 20, `xl` 32 px.

- Between cards and sections: `md` (the default of `Stack`).
- Inside a form: `sm`. Between buttons and chips in a row: `xs`.
- A label and its value lines in a card: 4 to 6 px.
- Page padding `md`, card padding `md`, cards in a phone list `sm`, sign-in card `xl`.

**Shape**

- Corners: 10 px on controls, 16 px on cards and windows.
- Cards have a 1 px border and no shadow. Only things that float (menus, popovers, windows, the sign-in card) have one.
- No gradients, no full-page pictures behind work. A background illustration belongs only behind pages with almost nothing on them, such as sign-in.
- Leave out decoration that says nothing. Whitespace and borders do the grouping.

**Widths**

| What | Width |
| --- | --- |
| Editor window | 780 px; up to 1440 px if it has many tabs; at least 1040 px with a wide table inside |
| Forms inside a wide window | stay at 716 px |
| Sign-in card | 400 px |
| Help text | 860 px at most |
| Tooltip / (i) bubble | 320 px at most / 300 px |

**Breakpoints:** below 48em (768 px) the menu becomes a burger and editors fill the screen. Below 62em (992 px) tables become cards.
