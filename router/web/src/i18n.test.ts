// src/i18n.test.ts
import { expect, it } from 'vitest';

const files = import.meta.glob('./locales/*.json', { import: 'default', eager: true }) as Record<string, object>;
const code = Object.values(import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.*'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>).join('\n');
const flat = (o: object, p = ''): [string, string][] => Object.entries(o).flatMap(([k, v]) => (typeof v === 'string' ? [[p + k, v] as [string, string]] : flat(v as object, `${p}${k}.`)));
const all = Object.fromEntries(Object.entries(files).map(([f, o]) => [f.slice(10, -5), new Map(flat(o))]));
const plain = (k: string) => k.replace(/_(one|other)$/, '');
const en = [...all.en.keys()], used = new Set([...code.matchAll(/\b(?:t|tk)\(\s*'([\w.]+)'/g)].map((m) => m[1]));
/** t(`err.${code}`) uses all of err. */
const begins = [...code.matchAll(/\bt\(\s*`([\w.]+)\$\{/g)].map((m) => m[1]);
const holes = (s = '') => [...s.matchAll(/{{(\w+)}}/g)].map((m) => m[1]).sort().join();

it('has a text for every key in the code', () => {
  const known = new Set(en.map(plain));
  expect([...used].filter((k) => !known.has(k))).toEqual([]);
});
it('has no unused text', () => expect(en.filter((k) => !used.has(plain(k)) && !begins.some((b) => k.startsWith(b)))).toEqual([]));
it.each(Object.keys(all).filter((l) => l !== 'en').concat('en'))('%s has the same keys and placeholders as English', (l) => {
  expect([...all[l].keys()].sort()).toEqual([...en].sort());
  expect(en.filter((k) => holes(all[l].get(k)) !== holes(all.en.get(k)))).toEqual([]);
});
