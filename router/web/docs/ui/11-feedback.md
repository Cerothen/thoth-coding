## 11. Feedback

| What happened | Show |
| --- | --- |
| Saved, done | Green notification top right, one word: "Saved" |
| An action failed | Red notification with the reason |
| Failed or refused fields | At the fields, and the list in a notification for 10 seconds |
| A state that lasts | `Alert` in the page or window, coloured by meaning, with the button that fixes it |
| Needs a decision | Confirmation window |
| Long work | `loading` on the button, then the result as a notification |

**Confirmation:** a small centred window.

- The title is the question with the number and kind: "Delete 2 projects?"
- The body names the items. If other things are affected, list them under "It will be removed from".
- The button repeats the verb ("Delete", not "OK"), red if it destroys something.
- For what can't be undone at all, the person types a given word or the item's name first.
- Ask only for deletes, lost work and actions with a wide effect. Everything else just happens.

**Tooltips** open under the mouse, on keyboard focus and by touch, where they stay for 10 seconds or until something else is touched. Text that ends in "…" always shows in full the same way.

**Motion** is rare: loaders, and the waiting logo while the app starts or connects. Stop all of it under `prefers-reduced-motion`.

**Layers** (`z-index`): editors 300 and up in steps of 10, search 500, help drawer 900, confirmation 1000, menus and tooltips 1100, notifications 1200. Escape closes only the top one.
