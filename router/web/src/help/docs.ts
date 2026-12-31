// src/help/docs.ts
import GithubSlugger from 'github-slugger';
import MiniSearch from 'minisearch';

const ROOT = '../../docs/guide/';
const files = import.meta.glob('../../docs/guide/*.md', { query: '?raw', import: 'default' }) as Record<string, () => Promise<string>>;
const pictures = import.meta.glob('../../docs/guide/images/*.{webp,png,jpg,svg}', { query: '?url', import: 'default', eager: true }) as Record<string, string>;

export const HOME = 'index.md';
export const allDocs = Object.keys(files).map((f) => f.slice(ROOT.length));
export const docExists = (path: string) => ROOT + path in files;
export const loadDoc = (path: string): Promise<string> => files[ROOT + path]?.() ?? Promise.reject(new Error(path));

/** An article, with or without a heading: projects.md#tasks. */
export interface Target { path: string; hash: string }
export const target = (to: string): Target => { const [path, hash = ''] = to.split('#'); return { path: path || HOME, hash }; };
/** Its address in the reader: /help/projects#tasks. */
export const helpRoute = ({ path, hash }: Target) => `/help/${path.replace(/\.md$/, '')}${hash ? `#${hash}` : ''}`;

/** The same as a link, for a new tab: the address after the # is the app's. */
export const helpHref = (to: Target) => `#${helpRoute(to)}`;

/** What a link or picture in an article leads to. */
export function resolve(from: string, href: string): { doc?: Target; url?: string } {
  if (/^[a-z][a-z+.-]*:/i.test(href)) return { url: href };
  const at = new URL(href, `https://docs/${from}`), path = decodeURIComponent(at.pathname.slice(1));
  return docExists(path) ? { doc: { path, hash: at.hash.slice(1) } } : { url: pictures[ROOT + path] };
}

export interface Section { id: string; path: string; hash: string; title: string; heading: string; text: string }
/** Cuts an article at its headings. */
export function sections(path: string, text: string): Section[] {
  const slug = new GithubSlugger(), out: Section[] = [];
  let code = false, title = '';
  for (const line of text.split('\n')) {
    if (/^\s*```/.test(line)) code = !code;
    const h = code ? null : /^(#{1,6})\s+(.*?)\s*#*$/.exec(line);
    if (h) {
      const heading = h[2].replace(/[`*]|\[([^\]]*)\]\([^)]*\)/g, '$1'), hash = slug.slug(heading);
      title ||= heading;
      out.push({ id: `${path}#${hash}`, path, hash, title, heading, text: '' });
    } else if (out.length) out[out.length - 1].text += `${line}\n`;
  }
  return out;
}

const plain = (md: string) => md.replace(/!\[[^\]]*\]\([^)]*\)/g, ' ').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/```\w*|^\s*[-*>]\s|[*`|]|:?-{3,}:?/gm, ' ').replace(/\s+/g, ' ').trim();
let index: Promise<{ find: (q: string) => Section[] }> | undefined;
/** Searches all articles; they are fetched at the first search. */
export function searchIndex() {
  index ??= (async () => {
    const all = (await Promise.all(allDocs.map(async (p) => sections(p, await loadDoc(p))))).flat().map((s) => ({ ...s, text: plain(s.text) }));
    const byId = new Map(all.map((s) => [s.id, s]));
    const mini = new MiniSearch<Section>({ fields: ['heading', 'title', 'text'], searchOptions: { boost: { heading: 4, title: 2 }, prefix: true, fuzzy: 0.15, combineWith: 'AND' } });
    mini.addAll(all);
    return { find: (q: string) => mini.search(q).slice(0, 20).map((r) => byId.get(r.id as string)!) };
  })();
  index.catch(() => { index = undefined; });
  return index;
}
