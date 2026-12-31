// src/kit/EditorStack.tsx
import { ActionIcon, Anchor, Breadcrumbs, Button, Group, Modal, ScrollArea, Text, Title } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { IconArrowLeft, IconX } from '@tabler/icons-react';
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { HelpLink, HelpTopic } from '../help/help';
import { editorHelp } from '../help/topics';
import { useConfirm, type ConfirmOptions } from './Confirm';
import { WantedOption } from './Option';

const MAX_DEPTH = 8, WIDTH = 780, WIDE = 1200;
export interface EditorProps { /** null: a new item. */ id: string | null; onClose: () => void; /** Lets the editor below link the new item. */ onSaved?: (id: string) => void }
interface Level { kind: string; id: string | null; title: string; onSaved?: (id: string) => void; /** The option to go to. */ option?: string }

const registry = new Map<string, { c: ComponentType<EditorProps>; /** For logs, the terminal and wide tables. */ wide?: boolean; window?: boolean }>();
/** One editor for each kind of item, registered where the kind is declared. */
export const registerEditor = (kind: string, c: ComponentType<EditorProps>, wide = false) => void registry.set(kind, { c, wide });
/** A window over the page that isn't the editor of a kind: a log, the terminal, changing several items at once. */
export const registerWindow = (name: string, c: ComponentType<EditorProps>, wide = false) => void registry.set(name, { c, wide, window: true });
export const editorKinds = () => [...registry].filter(([, r]) => !r.window).map(([k]) => k);
export const windowNames = () => [...registry].filter(([, r]) => r.window).map(([k]) => k);

type Open = (kind: string, id: string | null, onSaved?: (id: string) => void, option?: string) => void;
const Stack = createContext<{ open: Open; /** Puts another window in the place of the top one, without asking about changes. */ swap: Open }>({ open: () => {}, swap: () => {} });
/** useEditor().open('project', id), or null for a new one. */
export const useEditor = () => useContext(Stack);
const LevelCtx = createContext<{ kind: string; depth: number; titles: string[]; close: () => void; setTitle: (t: string) => void; setGuard: (g: (() => Promise<boolean>) | null) => void } | null>(null);

export function EditorStack({ children }: { children: ReactNode }) {
  const [levels, setLevels] = useState<Level[]>([]);
  const full = useMediaQuery('(max-width: 48em)');
  const now = useRef(levels);
  now.current = levels;
  const guards = useRef(new Map<number, () => Promise<boolean>>());
  const allowed = useRef(false), asking = useRef(false);

  const open = useCallback((kind: string, id: string | null, onSaved?: (id: string) => void, option?: string) => {
    if (now.current.length >= MAX_DEPTH || !registry.has(kind)) return;
    history.pushState({ editor: now.current.length + 1 }, '');
    setLevels((l) => [...l, { kind, id, title: '', onSaved, option }]);
  }, []);
  const swap = useCallback<Open>((kind, id, onSaved, option) => {
    guards.current.delete(now.current.length - 1);
    setLevels((l) => [...l.slice(0, -1), { kind, id, title: '', onSaved, option }]);
  }, []);
  // Closing goes through the history, so that the browser's back button stays in step.
  const close = useCallback(() => {
    if (history.state?.editor) { allowed.current = true; history.back(); } else setLevels((l) => l.slice(0, -1));
  }, []);
  const tryClose = useCallback(async () => {
    if (asking.current) return;
    asking.current = true;
    const ok = (await guards.current.get(now.current.length - 1)?.()) ?? true;
    asking.current = false;
    if (ok) close();
  }, [close]);

  useEffect(() => {
    const onPop = () => {
      const keep = history.state?.editor ?? 0, top = now.current.length;
      if (!allowed.current && top > keep && guards.current.has(top - 1)) {
        history.pushState({ editor: top }, ''); // the back button: stay and ask first
        void tryClose();
        return;
      }
      allowed.current = false;
      setLevels((l) => (l.length > keep ? l.slice(0, keep) : l));
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [tryClose]);

  const api = useMemo(() => ({ open, swap }), [open, swap]);
  const titles = levels.map((l) => l.title);
  return (
    <Stack.Provider value={api}>
      {children}
      <Modal.Stack>
        {levels.map((l, i) => {
          const { c: Editor, wide } = registry.get(l.kind)!, top = i === levels.length - 1;
          return (
            <Modal key={`${i}-${l.kind}-${l.id}`} opened onClose={() => void tryClose()} fullScreen={full} size={wide ? WIDE : WIDTH} padding={0} withCloseButton={false}
              closeOnClickOutside={false} closeOnEscape={top} trapFocus={top} zIndex={300 + i * 10}
              styles={{ body: { display: 'flex', flexDirection: 'column', height: full ? '100dvh' : '80vh' } }}>
              <LevelCtx.Provider value={{
                kind: l.kind, depth: i, titles, close: () => void tryClose(),
                setTitle: (title) => setLevels((ls) => (ls[i] && ls[i].title !== title ? ls.map((x, j) => (j === i ? { ...x, title } : x)) : ls)),
                setGuard: (g) => void (g ? guards.current.set(i, g) : guards.current.delete(i)),
              }}>
                <WantedOption.Provider value={l.option ?? ''}><Editor id={l.id} onClose={close} onSaved={l.onSaved} /></WantedOption.Provider>
              </LevelCtx.Provider>
            </Modal>
          );
        })}
      </Modal.Stack>
    </Stack.Provider>
  );
}

/** The inside of an editor: header and footer stay, the body scrolls, unsaved changes are guarded. */
export function EditorWindow({ title, tab, dirty = false, saving, readOnly, onSave, saveLabel, mayRepeat, leaving, footer, children }: { title: string; /** The open tab, for the help about it. */ tab?: string; dirty?: boolean; saving?: boolean; readOnly?: boolean; /** Without it the window only shows something and has just Close. */ onSave?: () => void; /** Instead of Save, where it does more than that. */ saveLabel?: string; /** The button works although nothing was changed: the values it opened with are worth saving. */ mayRepeat?: boolean; /** The question when closing, if not about unsaved changes. */ leaving?: ConfirmOptions; footer?: ReactNode; children: ReactNode }) {
  const level = useContext(LevelCtx)!;
  const { t } = useTranslation();
  const confirm = useConfirm();
  const live = useRef(level), question = useRef(leaving);
  live.current = level;
  question.current = leaving;
  useEffect(() => live.current.setTitle(title), [title]);
  useEffect(() => {
    if (!dirty) return;
    live.current.setGuard(() => confirm(question.current ?? { title: t('editor.discardTitle'), body: t('editor.discardBody'), confirmLabel: t('editor.discard'), danger: true }));
    const leave = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', leave);
    return () => { live.current.setGuard(null); window.removeEventListener('beforeunload', leave); };
  }, [dirty, confirm, t]);
  const help = editorHelp(level.kind, tab);
  const line = '1px solid var(--mantine-color-default-border)';
  return (
    <>
      <Group justify="space-between" wrap="nowrap" p="sm" style={{ borderBottom: line }}>
        <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
          {level.depth > 0 && <ActionIcon variant="subtle" onClick={level.close} aria-label={t('common.back')}><IconArrowLeft size={18} /></ActionIcon>}
          <div style={{ minWidth: 0 }}>
            {level.titles.length > 1 && <Breadcrumbs separatorMargin={4}>{level.titles.map((t, i) => (i < level.titles.length - 1 ? <Anchor key={i} component="span" size="xs" c="dimmed">{t || '…'}</Anchor> : <Text key={i} size="xs">{t || '…'}</Text>))}</Breadcrumbs>}
            <Title order={4} lineClamp={1}>{title}</Title>
          </div>
        </Group>
        <Group gap={4} wrap="nowrap">
          <HelpLink to={help} icon />
          <ActionIcon variant="subtle" onClick={level.close} aria-label={t('common.close')}><IconX size={18} /></ActionIcon>
        </Group>
      </Group>
      <ScrollArea style={{ flex: 1 }} p="md" type="auto"><HelpTopic value={help}>{children}</HelpTopic></ScrollArea>
      <Group justify="space-between" p="sm" style={{ borderTop: line }}>
        <div>{footer}</div>
        <Group>
          <Button variant="default" onClick={level.close}>{onSave ? t('common.cancel') : t('common.close')}</Button>
          {onSave && <Button onClick={onSave} loading={saving} disabled={readOnly || (!dirty && !mayRepeat)}>{saveLabel ?? t('common.save')}</Button>}
        </Group>
      </Group>
    </>
  );
}
