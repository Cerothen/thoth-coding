# Thoth branding

The logo is **Crew**: a round eye, a square eye and a half-circle smile.
Different shapes that add up to one face, like the models behind Thoth.

## Files

| File | Use it for |
| --- | --- |
| `logo-on-light.svg`, `logo-on-dark.svg` | The mark with the "thoth" lettering |
| `mark.svg` | The mark alone, 32 px and up |
| `favicon.svg` | 24 px and below: wider gaps and bigger pupils |
| `mark-ink.svg`, `mark-white.svg` | One color; the pupils are see-through |
| `app-icon.svg`, `app-icon-512.png` | App and home screen icons |
| `faces/` | Ready, thinking, working, done, needs you |
| `fonts/` | Outfit (SIL Open Font License, see `OFL.txt`) |

## Colors

| Name | Hex | Use |
| --- | --- | --- |
| Lapis | `#4A5BFF` | Round eye, main buttons (white text) |
| Gold | `#FFC52E` | The smile, active tab on dark |
| Faience | `#1FD1B9` | Square eye, drawings |
| Ink | `#12142B` | Text, dark backgrounds |
| Mist | `#F1F3FF` | Light backgrounds |

Lapis is too dark for small text on the Hub's dark background, so links there
use the lighter `#8C98FF`. On light backgrounds links use `#3F4FE8`.
Green, amber and red stay reserved for service status.

## Type

Outfit for the name and headings (600). Interface text stays in the system
font, and commands in the system's monospace font.

## Rules

- Keep space around the logo equal to half an eye.
- Don't recolor single shapes, stretch or outline the mark.
- Write the name in lowercase in the logo and as "Thoth" in text.

The Hub has its own copies of `favicon.svg` and the font in
`router/thoth_router/static/`; a test checks that they match these.
