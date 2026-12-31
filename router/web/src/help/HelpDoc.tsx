// src/help/HelpDoc.tsx
import { Alert, Anchor, Image, Loader, Modal, ScrollArea, Table, Text, Typography } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { isValidElement, useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react';
import Markdown, { type Components } from 'react-markdown';
import rehypeSlug from 'rehype-slug';
import remarkGfm from 'remark-gfm';
import { useTranslation } from 'react-i18next';
import { helpHref, loadDoc, resolve, type Target } from './docs';
import { useEscape } from './escape';

/** Headings get ids of their own, so that an article beside a page can't clash with it. */
const PREFIX = 'help-';
/** A plain click stays in the app; with Ctrl or the middle button the browser opens a tab as usual. */
export const plainClick = (e: MouseEvent) => e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey;
const words = (n: ReactNode): string => (typeof n === 'string' ? n : Array.isArray(n) ? n.map(words).join('') : isValidElement<{ children?: ReactNode }>(n) ? words(n.props.children) : '');

/** One article, for the reader and the slide-out alike. Links between articles call `onOpen`. */
export function HelpDoc({ path, hash, onOpen }: Target & { onOpen: (t: Target) => void }) {
  const { t, i18n } = useTranslation();
  const box = useRef<HTMLDivElement>(null);
  const [large, setLarge] = useState<{ src: string; alt: string } | null>(null);
  useEscape(!!large, () => setLarge(null));
  const q = useQuery({ queryKey: ['help', path], queryFn: () => loadDoc(path), staleTime: Infinity, retry: false });
  useEffect(() => {
    if (!q.data) return;
    const at = hash && box.current?.querySelector(`#${CSS.escape(PREFIX + hash)}`);
    (at || box.current)?.scrollIntoView({ block: 'start' });
  }, [q.data, path, hash]);
  if (q.error) return <Text c="red">{t('help.missing')}</Text>;
  if (!q.data) return <Loader size="sm" />;
  const parts: Components = {
    a: ({ href = '', children }) => {
      const to = resolve(path, href);
      if (to.doc) return <Anchor href={helpHref(to.doc)} onClick={(e) => { if (plainClick(e)) { e.preventDefault(); onOpen(to.doc!); } }}>{children}</Anchor>;
      return to.url ? <Anchor href={to.url} target="_blank" rel="noreferrer">{children}</Anchor> : <>{children}</>;
    },
    img: ({ src = '', alt = '' }) => {
      const url = resolve(path, String(src)).url;
      return url && <button type="button" className="ui-help-picture" title={t('help.enlarge')} onClick={() => setLarge({ src: url, alt })}><img src={url} alt={alt} loading="lazy" /></button>;
    },
    table: ({ children }) => <ScrollArea type="auto" offsetScrollbars="x"><Table striped withTableBorder mb="md">{children}</Table></ScrollArea>,
    blockquote: ({ children }) => <Alert variant="light" color={/^\s*Warning/.test(words(children)) ? 'orange' : 'blue'} mb="md" className="ui-help-note">{children}</Alert>,
  };
  return (
    <div ref={box} className="ui-help">
      {!i18n.language.startsWith('en') && <Text size="xs" c="dimmed" mb="xs">{t('help.english')}</Text>}
      <Typography lang="en"><Markdown skipHtml remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeSlug, { prefix: PREFIX }]]} components={parts}>{q.data}</Markdown></Typography>
      <Modal opened={!!large} onClose={() => setLarge(null)} size="auto" title={large?.alt} centered zIndex={950} closeOnEscape={false}>
        {large && <Image src={large.src} alt={large.alt} fit="contain" mah="80vh" />}
      </Modal>
    </div>
  );
}
