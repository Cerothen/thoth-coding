import { api, queries } from '../app/api';
import { splitAccess } from '../app/data';
import type { Access, AccessEntry, Rules } from '../app/types';

export const RULE_KINDS = ['deny', 'ask', 'allow'] as const;
export const entryOf = (d: Access, id: string): AccessEntry => { const [section, name] = splitAccess(id); return section === 'default' ? d.settings.default : d.settings[section][name] ?? {}; };
/** The draft of an entry: a mode for each area, and the rules as lines of text. */
export interface AccessDraft { areas: Record<string, string>; rules: Record<(typeof RULE_KINDS)[number], string> }
export const INHERIT = 'default', KEEP = '';
export const draftOf = (d: Access, id: string | null): AccessDraft => {
  const e = id ? entryOf(d, id) : {};
  return {
    areas: Object.fromEntries(d.areas.map(({ area }) => [area, String(e[area] ?? (id === 'default:' ? 'allow' : INHERIT))])),
    rules: Object.fromEntries(RULE_KINDS.map((k) => [k, (e.rules?.[k] ?? []).join('\n')])) as AccessDraft['rules'],
  };
};
/** Only what differs from the saved entry. */
export function changesOf(now: AccessDraft, before: AccessDraft): AccessEntry {
  const out: AccessEntry = Object.fromEntries(Object.entries(now.areas).filter(([a, m]) => m !== KEEP && m !== before.areas[a]));
  if (JSON.stringify(now.rules) !== JSON.stringify(before.rules)) out.rules = Object.fromEntries(RULE_KINDS.map((k) => [k, now.rules[k].split('\n')])) as Rules;
  return out;
}
/** Saves changes of several entries together, on top of what is saved now: a change made elsewhere meanwhile isn't lost. */
export async function saveAccess(changes: [id: string, change: AccessEntry][]) {
  const { settings } = await api<Access>('tool-access');
  for (const [id, change] of changes) {
    const [section, name] = splitAccess(id);
    Object.assign(section === 'default' ? settings.default : (settings[section][name] ??= {}), change);
  }
  queries.setQueryData(['access', 'tool-access'], await api<Access>('tool-access', { settings }));
}
/** What an entry sets itself, by mode: { deny: ['web'] }. The rest is inherited. */
export const summary = (d: Access, id: string) => {
  const e = entryOf(d, id);
  return { modes: d.modes.map(({ mode }) => ({ mode, areas: d.areas.map((a) => a.area).filter((a) => e[a] === mode) })).filter((x) => x.areas.length), rules: Object.values(e.rules ?? {}).reduce((n, l) => n + (l?.length ?? 0), 0) };
};
