## 16. Planning and reuse

Most work on an app like this is the same few things again: a kind with a list and an editor. Plan so that each is written once.

### The plan

Write it before coding, show it to the person who asked, and keep it in `docs/ui/plan.md` while the work lasts. This is a whole one:

```
Goal     Lend tools to neighbours and see what is out.
Kinds    tool (name, color, note) · neighbour (name, phone) · loan (tool → 1, neighbour → 1, due)
Links    loan → tool: PickLink · loan → neighbour: PickLink · Used by on both
Pages    Dashboard: due today · Loans · Tools · Neighbours · Settings (exists)
Options  loan: tool, neighbour, due · tool: color, note · neighbour: phone
Reuse    ItemList, useDraft, EditorWindow for all three · Bar and Line on the dashboard
New      DateField in src/kit (due here, later also in reports) · rule "phone" in rules.ts
Help     loans.md, tools.md, neighbours.md
Order    neighbour, tool, loan, dashboard
```

- **Kinds first.** What is it, what does it hold, what does it point to? If two kinds share nearly all fields, they are one kind with a type.
- **Name a component for every part.** What has none stands under *New*, with the second place that will use it. If there is no second place, it stays in its page.
- **Look for the repetition** across the whole plan, not page by page: the same field, card or filter in two places is one component.
- **Order:** what others point to comes first, because linking needs it.
- What isn't clear goes to the person as one question with the plan, not later in the middle of the work.

### Where things live

| Place | Holds | May import |
| --- | --- | --- |
| `src/kit/` | What two or more pages use. Knows no kind by name | Mantine, `app/data.ts` |
| `src/help/`, `src/app/` | Help; shell, map, search, data | kit |
| `src/pages/` | One file per kind or page: columns, fields, checks, nothing else | kit, help, app |

A page over 250 lines is refused by ESLint. Split off what repeats, not just any piece.

### Kit components

- **Small and general:** takes values and callbacks, gets its texts already translated, holds no rules about one kind.
- **A new prop beats a second component**, as long as the prop says one thing (`ordered`, `readOnly`). If a component needs a third switch that only one page uses, let it take `children` or a render function instead.
- **Change it once, for everybody.** When a page needs a different look, ask whether all pages should have it.
- **Not too early.** Two similar pieces that change for different reasons stay apart.

### Building with few tokens

- **One kind from end to end first**, with list, editor, links, texts, map and help. Check it, then make the others after its pattern, several in one go.
- **Write each file once.** With the plan done, page, texts in four languages, map entries and article go in a single step instead of one after the other.
- **Repeated changes by script** (`sed`, a few lines of Node), not by editing twenty files by hand.
- **Let the checks find mistakes.** Run them after a finished step, show only failures (`vitest run --reporter=dot`), and don't read the code again to be sure.
- **Look once:** one picture on a wide screen and one at 390 px in German per page. Not after every change.
- **Stop at the plan.** No settings, variants or abstractions for later.
- For a long job, a commit per kind and a tick in `plan.md`. A new session then needs only the plan and the section it works on.
