// src/help/help.test.ts
import { expect, it } from 'vitest';
import { tree } from '../app/tree';
import { editorKinds, windowNames } from '../kit/EditorStack';
import { allDocs, docExists, HOME, loadDoc, resolve, sections, target } from './docs';
import { EDITOR_HELP, PAGE_HELP } from './topics';

const headings = async (path: string) => new Set(sections(path, await loadDoc(path)).map((s) => s.hash));
const found = async (to: string) => { const { path, hash } = target(to); return docExists(path) && (!hash || (await headings(path)).has(hash)); };

it('has help for every page, tab and editor', () => {
  const pages = tree.flatMap((g) => g.pages).filter((p) => p.id !== 'help').flatMap((p) => p.tabs?.map((t) => `${p.id}/${t.id}`) ?? [p.id]);
  expect(pages.filter((p) => !PAGE_HELP[p])).toEqual([]);
  expect([...editorKinds(), ...windowNames()].filter((k) => !EDITOR_HELP[k])).toEqual([]);
});
it('names articles and headings that exist', async () => {
  const missing: string[] = [];
  for (const to of [...Object.values(PAGE_HELP), ...Object.values(EDITOR_HELP)]) if (!(await found(to))) missing.push(to);
  expect(missing).toEqual([]);
});
it('has no dead link or picture', async () => {
  const dead: string[] = [];
  for (const from of allDocs) {
    for (const [, bang, href] of (await loadDoc(from)).replace(/```[\s\S]*?```/g, '').matchAll(/(!?)\[[^\]]*\]\(([^)\s]+)\)/g)) {
      const { doc, url } = resolve(from, href);
      if (bang ? !url : doc ? !(await found(`${doc.path}#${doc.hash}`)) : !url) dead.push(`${from}: ${href}`);
    }
  }
  expect(dead).toEqual([]);
});
it('lists every article in the contents', async () => {
  const home = await loadDoc(HOME);
  expect(allDocs.filter((d) => d !== HOME && !home.includes(`](${d})`))).toEqual([]);
});
