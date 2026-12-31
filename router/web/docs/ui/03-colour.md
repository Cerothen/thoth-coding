## 3. Colour

### Main palette

| Step | Teal (`main`) | Clay (`clay`) |
| --- | --- | --- |
| 0 | `#e6f4f2` | `#fff0ea` |
| 1 | `#c8e6e1` | `#ffdccf` |
| 2 | `#9dd2ca` | `#ffbba3` |
| 3 | `#6dbab0` | `#ff9c78` |
| 4 | `#3fa196` | `#f77f52` |
| 5 | `#14827a` (filled, dark themes) | `#d8602f` |
| 6 | **`#0a6b63`** (filled, light themes) | `#b84a24` |
| 7 | `#08584f` | `#9a3c1b` |
| 8 | `#07493f` | `#7e3116` |
| 9 | `#073f3b` | `#652711` |

The accent is coral `#ff8a5c`. It is for small marks in the logo and illustrations. Never use it for text on a light ground (2.3:1).

### Themes

A theme is only a page colour, a surface colour, a scheme and a main colour. The page is slightly darker than the surface, so cards stand out without shadows. Header, sidebar, cards and windows all use the surface.

| Theme | Scheme | Page | Surface | Main |
| --- | --- | --- | --- | --- |
| **Temple** (default, light) | light | `#f8f4e9` | `#fffdf7` | main |
| **Nightfall** (default, dark) | dark | `#052522` | `#0a312e` | main |
| Marble | light | `#edf4f2` | `#ffffff` | main |
| Terracotta | light | `#faeee6` | `#fffaf6` | clay |
| Dark | dark | `#1a1b1e` | `#25262b` | main |
| Light | light | `#f8f9fa` | `#ffffff` | main |
| Midnight | dark | `#0b1020` | `#131a2e` | indigo |
| Graphite | dark | `#161616` | `#202020` | gray |
| Forest | dark | `#0f1a14` | `#16261d` | green |
| Plum | dark | `#1a1020` | `#25182d` | grape |
| Ember | dark | `#1c1210` | `#2a1b17` | orange |
| Paper | light | `#f4f1ea` | `#fffdf8` | dark |
| Sky | light | `#eef6fb` | `#ffffff` | cyan |
| Sage | light | `#eef3ee` | `#fbfdfb` | teal |
| Sand | light | `#f6f0e4` | `#fffcf5` | yellow |
| Rose | light | `#fbeff1` | `#fffafb` | pink |

- Without a choice, a person gets Temple or Nightfall, whichever fits their device's setting.
- In the theme list the whole app wears a theme while it is pointed at, and goes back when the list closes.
- Nightfall replaces Mantine's greys with teal ones (`NIGHT` in the code). Without that, dark teal pages get grey fields that look foreign.

### Meaning

Colour always means the same thing, and a word or icon always says it too.

| Colour | Means | Examples |
| --- | --- | --- |
| Main | What this page is for, what is selected | Primary button, active menu entry, changed tab |
| Green | Worked, on, healthy | "Saved" notification, online |
| Yellow | Careful, partly used, waiting | Someone else is editing, time used |
| Orange | Something needs attention | No answer, expired, low battery |
| Red | Failed, wrong, destructive | Field errors, Delete, nothing left |
| Blue | Information, resting | Neutral notes, asleep |
| Gray | New, unknown, extra detail | Hints in badges |

Use Mantine's variables (`--mantine-color-error`, `--mantine-color-default-border`, `--mantine-color-dimmed`, `--mantine-primary-color-light`) and the theme's `--app-page`. A hex value in a component is a mistake, except for a colour that a person picked.

### Colours people pick

Items can have a colour, shown as a 10 px dot before the name and nowhere loud. Offer swatches instead of a free picker:

`#e03131` `#f08c00` `#fab005` `#2f9e44` `#12b886` `#1c7ed6` `#4263eb` `#7048e8` `#ae3ec9` `#d6336c` `#495057`

On a badge filled with such a colour, choose black or white text by contrast.

### Changing the hue for the new project

To keep the feel with another colour, change `main` (ten steps, light to dark), `NIGHT`, and the page and surface of the first two themes. Keep the page a pale warm tint in light and a very dark shade of the main colour in dark. Nothing else has colours of its own.
