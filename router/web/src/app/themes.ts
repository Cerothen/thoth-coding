// src/app/themes.ts
import { Button, Card, createTheme, InputWrapper, Modal, NavLink, Popover, Tooltip, type MantineColorsTuple } from '@mantine/core';

export interface ThemeDef { id: string; name: string; scheme: 'light' | 'dark'; primary: string; page: string; surface: string }

const own: Record<'main' | 'clay', MantineColorsTuple> = {
  main: ['#eef0ff', '#dfe3ff', '#bdc5ff', '#8c98ff', '#6675ff', '#4a5bff', '#3f4fe8', '#3341c4', '#29349c', '#1f2877'],
  clay: ['#fff0ea', '#ffdccf', '#ffbba3', '#ff9c78', '#f77f52', '#d8602f', '#b84a24', '#9a3c1b', '#7e3116', '#652711'],
};
/** Greys of the dark theme in the main hue: text, borders, fields and cards. */
const NIGHT: MantineColorsTuple = ['#e6e8f6', '#cdd1ea', '#a3a9cf', '#7c83ad', '#363b68', '#2b3058', '#22264a', '#1b1e3d', '#12142b', '#0c0e20'];

/** Thoth's own blue and ink (branding/README.md) in place of the guide's teal. The first is the light default, the second the dark one. */
export const THEMES: ThemeDef[] = [
  { id: 'light', name: 'Papyrus', scheme: 'light', primary: 'main', page: '#f8f4e9', surface: '#fffdf7' },
  { id: 'ink', name: 'Ink', scheme: 'dark', primary: 'main', page: '#12142b', surface: '#1b1e3d' },
  { id: 'mist', name: 'Mist', scheme: 'light', primary: 'main', page: '#f1f3ff', surface: '#ffffff' },
  { id: 'terracotta', name: 'Terracotta', scheme: 'light', primary: 'clay', page: '#faeee6', surface: '#fffaf6' },
  { id: 'dark', name: 'Dark', scheme: 'dark', primary: 'main', page: '#1a1b1e', surface: '#25262b' },
  { id: 'plain', name: 'Light', scheme: 'light', primary: 'main', page: '#f8f9fa', surface: '#ffffff' },
  { id: 'midnight', name: 'Midnight', scheme: 'dark', primary: 'indigo', page: '#0b1020', surface: '#131a2e' },
  { id: 'graphite', name: 'Graphite', scheme: 'dark', primary: 'gray', page: '#161616', surface: '#202020' },
  { id: 'forest', name: 'Forest', scheme: 'dark', primary: 'green', page: '#0f1a14', surface: '#16261d' },
  { id: 'plum', name: 'Plum', scheme: 'dark', primary: 'grape', page: '#1a1020', surface: '#25182d' },
  { id: 'ember', name: 'Ember', scheme: 'dark', primary: 'orange', page: '#1c1210', surface: '#2a1b17' },
  { id: 'paper', name: 'Paper', scheme: 'light', primary: 'dark', page: '#f4f1ea', surface: '#fffdf8' },
  { id: 'sky', name: 'Sky', scheme: 'light', primary: 'cyan', page: '#eef6fb', surface: '#ffffff' },
  { id: 'sage', name: 'Sage', scheme: 'light', primary: 'teal', page: '#eef3ee', surface: '#fbfdfb' },
  { id: 'sand', name: 'Sand', scheme: 'light', primary: 'yellow', page: '#f6f0e4', surface: '#fffcf5' },
  { id: 'rose', name: 'Rose', scheme: 'light', primary: 'pink', page: '#fbeff1', surface: '#fffafb' },
];
export const themeById = (id: string | undefined, dark: boolean) => THEMES.find((t) => t.id === id) ?? THEMES[dark ? 1 : 0];

const SYSTEM = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const HEADING = `"Outfit", ${SYSTEM}`;
/** Windows go up to 1000. Lists, menus and hints open from them, so they lie above. */
export const ABOVE_WINDOWS = 1100;
export const PALETTE = ['#e03131', '#f08c00', '#fab005', '#2f9e44', '#12b886', '#1c7ed6', '#4263eb', '#7048e8', '#ae3ec9', '#d6336c', '#495057'];

export const mantineTheme = (t: ThemeDef) => createTheme({
  colors: t.id === 'ink' ? { ...own, dark: NIGHT } : own,
  primaryColor: t.primary,
  ...(t.primary in own ? { primaryShade: { light: 6, dark: 5 } as const } : {}),
  defaultRadius: 'md',
  radius: { md: '10px', lg: '16px' },
  fontFamily: SYSTEM,
  headings: { fontFamily: HEADING, fontWeight: '600' },
  components: {
    Button: Button.extend({ styles: { label: { fontWeight: 600 } } }),
    Card: Card.extend({ defaultProps: { radius: 'lg' } }),
    Modal: Modal.extend({ defaultProps: { radius: 'lg' }, styles: { title: { fontFamily: HEADING, fontWeight: 600 } } }),
    NavLink: NavLink.extend({ styles: { root: { borderRadius: 'var(--mantine-radius-md)' } } }),
    InputWrapper: InputWrapper.extend({ defaultProps: { inputWrapperOrder: ['label', 'input', 'description', 'error'] } }),
    Popover: Popover.extend({ defaultProps: { zIndex: ABOVE_WINDOWS } }), // selects, menus and date pickers too
    Tooltip: Tooltip.extend({ defaultProps: { zIndex: ABOVE_WINDOWS } }),
  },
});

/** Mantine paints cards, header, sidebar and windows with --mantine-color-body. */
export function applyThemeVars(t: ThemeDef, root = document.documentElement) {
  root.style.setProperty('--mantine-color-body', t.surface);
  root.style.setProperty('--app-page', t.page);
  // Mantine's tonal colours are nearly black for a colour this deep on a dark ground.
  const tint = t.scheme === 'dark' ? { '': 'rgba(102, 117, 255, .24)', '-hover': 'rgba(102, 117, 255, .34)', '-color': own.main[1] } : { '': '', '-hover': '', '-color': '' };
  for (const [k, v] of Object.entries(tint)) root.style.setProperty(`--mantine-color-main-light${k}`, v);
}
