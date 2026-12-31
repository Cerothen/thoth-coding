import { ActionIcon, Anchor, Box, Button, Code, Group, Progress, Spoiler, Text, Textarea, type TextareaProps } from '@mantine/core';
import { IconCopy } from '@tabler/icons-react';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { copy } from './notify';

/** An item's colour before its name. */
export const ColorDot = ({ color }: { color?: string }) => (color ? <Box component="span" aria-hidden style={{ display: 'inline-block', width: 10, height: 10, borderRadius: '50%', background: color, flexShrink: 0 }} /> : null);

/** A thin bar beside a number. `label` says the same in words. */
export function Bar({ parts, full, label }: { parts: { value: number; color: string }[]; full: number; label: string }) {
  if (full <= 0) return null;
  return <Progress.Root size={8} role="img" aria-label={label} title={label}>{parts.filter((x) => x.value > 0).map((x) => <Progress.Section key={x.color} withAria={false} value={Math.min(100, (100 * x.value) / full)} color={x.color} />)}</Progress.Root>;
}

/** Label left and dimmed, value right: the lines of a status card. */
export const Line = ({ label, children }: { label: string; children: ReactNode }) => <Group justify="space-between" align="flex-start" gap="xs" wrap="nowrap"><Text size="sm" c="dimmed" style={{ flexShrink: 0 }}>{label}</Text><Text size="sm" ta="right" component="div" style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{children}</Text></Group>;

/** A name with a smaller, dimmed line below it. */
export const TwoLines = ({ note, children }: { note?: ReactNode; children: ReactNode }) => <div><Text size="sm" component="div">{children}</Text>{note && <Text size="xs" c="dimmed" component="div">{note}</Text>}</div>;

/** A text with `code` and **bold** in it. */
export const Rich = ({ text }: { text: string }) => <>{text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((x, i) => (x.startsWith('`') ? <Code key={i}>{x.slice(1, -1)}</Code> : x.startsWith('**') ? <b key={i}>{x.slice(2, -2)}</b> : x))}</>;
/** What a page or part of it is for. */
export const Lead = ({ text }: { text: string }) => <Text size="sm" c="dimmed" component="p" m={0} maw={860}><Rich text={text} /></Text>;

/** The words of a program, cut to a line until somebody wants them all. */
export function Details({ text }: { text: string }) {
  const { t } = useTranslation();
  return <Spoiler maxHeight={0} showLabel={t('common.details')} hideLabel={t('common.less')} styles={{ control: { fontSize: 'var(--mantine-font-size-xs)' } }}><Group gap={4} align="flex-start" wrap="nowrap"><div style={{ flex: 1, minWidth: 0 }}><Pre text={text} /></div><ActionIcon variant="subtle" aria-label={t('common.copy')} title={t('common.copy')} onClick={() => void copy(text)}><IconCopy size={16} /></ActionIcon></Group></Spoiler>;
}
/** Text exactly as a program wrote it, with its links. */
export const Pre = ({ text, max = 260 }: { text: string; max?: number }) => <pre className="ui-pre" style={{ maxHeight: max }}>{linked(text)}</pre>;
const linked = (text: string) => text.split(/(https?:\/\/[^\s<>"']+)/).map((x, i) => (i % 2 ? <Anchor key={i} href={x} target="_blank" rel="noopener noreferrer" inherit>{x}</Anchor> : x));

/** Output that grows. It stays at the end unless somebody scrolled up. */
export function LogBox({ text, empty }: { text: string; empty?: string }) {
  const box = useRef<HTMLPreElement>(null), end = useRef(true);
  useEffect(() => { if (end.current && box.current) box.current.scrollTop = box.current.scrollHeight; }, [text]);
  return <pre ref={box} className="ui-pre ui-log" tabIndex={0} onScroll={(e) => { const b = e.currentTarget; end.current = b.scrollTop + b.clientHeight >= b.scrollHeight - 30; }}>{text ? linked(text) : empty}</pre>;
}
/** The lines that an address of the API sends as they appear. */
export function useLines(path: string | null) {
  const [text, setText] = useState(''), [live, setLive] = useState(false);
  useEffect(() => {
    if (!path) return;
    setText('');
    const s = new EventSource(`hub/api/${path}`);
    let waiting = '';
    s.onopen = () => setLive(true);
    s.onerror = () => setLive(false);
    s.onmessage = (e) => { waiting += `${e.data}\n`; };
    // A busy log would otherwise draw the page anew for every line.
    const draw = setInterval(() => { if (waiting) { const more = waiting; waiting = ''; setText((x) => (x + more).slice(-200_000)); } }, 250);
    return () => { s.close(); clearInterval(draw); };
  }, [path]);
  return { text, live };
}

/** Several lines in the font of code: rules, arguments, prompts. */
export const CodeArea = (p: TextareaProps) => <Textarea autosize minRows={3} maxRows={16} {...p} styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)', fontSize: 'var(--mantine-font-size-xs)' } }} />;
/** A link that looks like a button and opens a tab. */
export const OutLink = ({ href, children }: { href: string; children: ReactNode }) => <Button component="a" href={href} target="_blank" rel="noopener" variant="light" size="compact-sm">{children}</Button>;
