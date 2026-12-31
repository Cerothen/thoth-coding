// src/help/help.tsx
import { ActionIcon, Anchor, Button, Drawer, Group, Popover, Text } from '@mantine/core';
import { IconArrowLeft, IconExternalLink, IconHelpCircle, IconInfoCircle } from '@tabler/icons-react';
import { createContext, useContext, useMemo, useState, type MouseEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { helpHref, target, type Target } from './docs';
import { useEscape } from './escape';
import { HelpDoc, plainClick } from './HelpDoc';

const Ctx = createContext<{ show: (to: string) => void }>({ show: () => {} });
/** useHelp().show('projects.md#tasks') slides an article out. */
export const useHelp = () => useContext(Ctx);
/** The article about the page or editor around a field, for the link in its (i). */
const Topic = createContext('');
export const HelpTopic = Topic.Provider;

/** The slide-out. Around the whole app, so that it lies over pages and editors. */
export function HelpProvider({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const [seen, setSeen] = useState<Target[]>([]);
  const [opened, setOpened] = useState(false);
  const now = seen.at(-1);
  useEscape(opened, () => setOpened(false));
  const api = useMemo(() => ({ show: (to: string) => { setSeen([target(to)]); setOpened(true); } }), []);
  return (
    <Ctx.Provider value={api}>
      {children}
      <Drawer opened={opened} onClose={() => setOpened(false)} position="right" size="lg" closeOnEscape={false} zIndex={900} overlayProps={{ backgroundOpacity: 0.25 }}
        title={
          <Group gap="xs">
            {seen.length > 1 && <ActionIcon variant="subtle" aria-label={t('common.back')} onClick={() => setSeen((s) => s.slice(0, -1))}><IconArrowLeft size={18} /></ActionIcon>}
            <Text fw={600}>{t('nav.help')}</Text>
            {now && <Button component="a" href={helpHref(now)} target="_blank" size="compact-sm" variant="subtle" rightSection={<IconExternalLink size={14} />}>{t('help.newTab')}</Button>}
          </Group>
        }>
        {now && <HelpDoc {...now} onOpen={(to) => setSeen((s) => [...s, to])} />}
      </Drawer>
    </Ctx.Provider>
  );
}

/** Slides out the article about this place. `icon`: only the question mark, for window headers. */
export function HelpLink({ to, icon }: { to: string; icon?: boolean }) {
  const { t } = useTranslation();
  const { show } = useHelp();
  const go = { href: helpHref(target(to)), onClick: (e: MouseEvent) => { if (plainClick(e)) { e.preventDefault(); show(to); } } };
  return icon
    ? <ActionIcon component="a" variant="subtle" aria-label={t('nav.help')} title={t('nav.help')} {...go}><IconHelpCircle size={18} /></ActionIcon>
    : <Button component="a" variant="subtle" size="compact-sm" leftSection={<IconHelpCircle size={16} />} style={{ flexShrink: 0 }} {...go}>{t('nav.help')}</Button>;
}

/** The (i) that explains one field with the text `info.<id>`. It sits inside a <label>, which must not react to it. */
export function Info({ id }: { id: string }) {
  const { t } = useTranslation();
  const { show } = useHelp();
  const topic = useContext(Topic);
  const [opened, setOpened] = useState(false);
  useEscape(opened, () => setOpened(false));
  return (
    <Popover width={300} position="top" withArrow shadow="md" opened={opened} onChange={setOpened} withinPortal>
      <Popover.Target>
        <ActionIcon variant="transparent" size={18} color="gray" className="ui-info" aria-label={t('help.what')} onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpened((o) => !o); }}><IconInfoCircle size={15} /></ActionIcon>
      </Popover.Target>
      <Popover.Dropdown onClick={(e) => e.stopPropagation()}>
        <Text size="sm" fw={400}>{t(`info.${id}`)}</Text>
        {topic && <Anchor size="xs" href={helpHref(target(topic))} onClick={(e) => { if (plainClick(e)) { e.preventDefault(); setOpened(false); show(topic); } }}>{t('help.more')}</Anchor>}
      </Popover.Dropdown>
    </Popover>
  );
}
/** <TextInput {...info('color', t('f.color'))} /> shows the text `info.color`. */
export const info = (id: string, label: string) => ({ label: <>{label}<Info id={id} /></>, 'aria-label': label });
