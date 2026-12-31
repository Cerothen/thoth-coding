## 12. Behaviour and wording

**Data**

- Pages update by themselves. One WebSocket tells the app that something changed, and it fetches what is on screen again, at most every 2 seconds. Without a WebSocket, fetch again when the window gets focus.
- Show the last known data while fetching. No full-page spinners after the first load.
- Choices about how a table looks are kept in the browser; personal settings are kept on the server.
- Dates, numbers and durations go through one formatter that uses the person's language and time zone. Recent times are relative ("3 minutes ago"), older ones a date.
- The app can be installed. After an update it reloads by itself when nobody is in the middle of something; otherwise a notification offers **Update now**.

**Wording**

- Sentence case everywhere: "New project", not "New Project".
- Short, plain sentences to "you". No exclamation marks, no "Oops", no "please".
- Buttons are verbs: Open, Edit, Save, Approve. Use the same word for the same thing on every page.
- Hints say what a setting does, then its limit: "Shown as a dot beside the name wherever this is listed. It changes nothing else."
- Empty and refused states say what to do next.
- Never show codes, ids or a raw server message if a sentence is known.

### Languages

The app speaks **English, French, German and Italian from the first commit**. Adding languages later means touching every file, so it isn't put off.

- **No text in the code.** Every visible word is a key in `src/locales/en.json`, `fr.json`, `de.json` and `it.json`. That includes labels, hints, (i) texts, errors, notifications, `aria-label`s, titles and the names in the map. ESLint refuses text in JSX.
- **All four in the same commit.** A test fails if a key is missing in a language, isn't used, or has other placeholders than in English.
- **Whole sentences, never glued together.** `New {{what}}` can't work: it is *Neues* Projekt, *Neue* Aufgabe. Each kind has its own texts: `kind.project.new`, `kind.task.new`.
- **Counts** use `_one` and `_other`: `Delete {{count}} project?`, `Delete {{count}} projects?`.
- **Dates, numbers and times** go only through `useFormat` (`Intl`), never through string operations.
- **Errors** are codes. The server sends `email`, the app shows `err.email` in the person's language. Data that people typed is never translated.
- **Choosing:** the browser's language at first, English if it is none of the four. In personal settings a person picks another. It changes at once, is kept with their account, and sets `<html lang>`.
- **Loading:** English is in the app; the others are fetched when they are used.
- **Room:** German and French are often a third longer. No fixed widths on things with text, rows of buttons may wrap, and pages are looked at in German on a phone.
- **Tone:** polite and plain: *vous* in French, *Sie* in German, *tu* in Italian. One word per thing, the same everywhere.
- **Help articles** are in English. In the other languages the reader says so in a line at the top, in that language. Their (i) texts are translated.

**Accessibility**

- Everything works by keyboard. Dragging always has up and down buttons.
- Icon buttons have an `aria-label`; bars and coloured dots have words or are hidden from screen readers.
- Touch targets in lists come with a menu, so nothing depends on hover.
- One known weak spot: Mantine's dimmed grey on the cream surface is about 3.0 to 3.3:1, below the 4.5:1 that WCAG asks for. The starter CSS darkens it a little. This differs from the original on purpose.
