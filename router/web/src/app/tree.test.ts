// src/app/tree.test.ts
import { expect, it } from 'vitest';
import { editorKinds } from '../kit/EditorStack';
import { kinds, tree } from './tree';

const code = Object.values(import.meta.glob('../pages/**/*.tsx', { query: '?raw', import: 'default', eager: true }) as Record<string, string>).join('\n');
const inCode = [...code.matchAll(/<Option id="([\w-]+)"/g)].map((m) => m[1]).sort();
const inTree = [...tree.flatMap((g) => g.pages).flatMap((p) => [p, ...(p.tabs ?? [])]), ...kinds].flatMap((x) => x.options ?? []).map((o) => o.id).sort();

it('maps every option that is on a page or in an editor, and no other', () => expect(inTree).toEqual(inCode));
it('maps every kind that has an editor', () => expect(kinds.map((k) => k.id).sort()).toEqual(editorKinds().sort()));
