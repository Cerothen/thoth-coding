import { Tabs } from '@mantine/core';
import { IconAlertCircle } from '@tabler/icons-react';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

export interface FormTab { id: string; label: string; /** Has unsaved changes. */ changed?: boolean; /** Has an error. */ wrong?: boolean; body: ReactNode }
/** The tabs of a longer editor. All stay mounted, so nothing typed is lost. `first`: the tab to open on. */
export function FormTabs({ tabs, first }: { tabs: FormTab[]; first?: string }) {
  const { t } = useTranslation();
  const [on, setOn] = useState(first ?? tabs[0].id);
  return (
    <Tabs value={on} onChange={(v) => v && setOn(v)} keepMounted>
      <Tabs.List mb="md" style={{ overflowX: 'auto', flexWrap: 'nowrap' }}>
        {tabs.map((x) => <Tabs.Tab key={x.id} value={x.id} c={x.wrong ? 'red' : x.changed ? 'var(--mantine-primary-color-light-color)' : undefined} leftSection={x.wrong ? <IconAlertCircle size={14} /> : undefined} aria-label={x.wrong ? t('editor.tabWrong', { tab: x.label }) : x.changed ? t('editor.tabChanged', { tab: x.label }) : undefined}>{x.label}</Tabs.Tab>)}
      </Tabs.List>
      {tabs.map((x) => <Tabs.Panel key={x.id} value={x.id}>{x.body}</Tabs.Panel>)}
    </Tabs>
  );
}
