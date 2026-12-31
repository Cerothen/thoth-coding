// src/kit/kit.test.ts
import { expect, it } from 'vitest';
import list from '../../docs/ui/components.md?raw';

const code = Object.entries(import.meta.glob(['./*.ts*', '!./*.test.ts'], { query: '?raw', import: 'default', eager: true }) as Record<string, string>);
const names = code.flatMap(([, text]) => [...text.matchAll(/^export (?:function|const) (\w+)/gm)].map((m) => m[1]));

it('lists every shared component in docs/ui/components.md', () => expect(names.filter((n) => !list.includes(`\`${n}\``))).toEqual([]));
