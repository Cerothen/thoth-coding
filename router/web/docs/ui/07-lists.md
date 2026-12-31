## 7. Lists

All lists use one table component (`DataTable` in section 14).

**On a wide screen**

- Border, rounded corners, stripes and hover. First and last columns stay in place when scrolling sideways.
- First column: colour dot and name. Then what tells items apart, then **Used by** (a count that opens a list of where), then **Updated**.
- Sorted by name at first. Every header sorts.
- Filters sit in the column headers: free text, or a pick list of the values that occur. Active filters appear above as badges that can be removed, with **Clear all**.
- A click anywhere on the row opens it. The last column has a tonal **Edit** (or **Open** for people who may only look) and a ⋮ menu. Delete is the menu's last entry, in red.
- Ticking rows shows a bar with the count, bulk actions, a red **Delete** and **Clear selection**.
- **New project** is top right, above the table. Extras such as Import are top left.

**On a small screen** each row is a card: name in bold, up to a few `Label: value` lines, a badge and the actions on the right. Each column says what it becomes: title, badge, line, or nothing. Filters and tick boxes stay.

**Report tables** differ: filters in a labelled row above the table, pages of 10, 25, 50, 100 or 250 rows (25 at first, the choice is remembered), a row of totals, and a **CSV** button. Totals and CSV cover all filtered rows, not just the page. No tick boxes.

**Empty:** the logo, small and faded, with "Nothing here yet." below. **Loading:** a small loader in the same place, never the empty text.
