import { Alert, Button } from '@mantine/core';
import { useTranslation } from 'react-i18next';
import { useHub } from '../app/data';
import { controllable, openUrl } from '../app/links';
import type { Service } from '../app/types';
import { useEditor } from '../kit/EditorStack';
import { ItemList } from '../kit/ItemList';
import { OutLink, TwoLines } from '../kit/parts';
import { useServiceActions } from './serviceActions';
import { ServiceState } from './ServiceCard';

export function Services() {
  const { t } = useTranslation();
  const editor = useEditor(), act = useServiceActions(), q = useHub(), d = q.data;
  const all = (action: 'start' | 'stop' | 'restart') => (r: Service[]) => void act(action, r.filter(controllable).map((s) => s.name));
  const one = (action: 'start' | 'stop' | 'restart', color?: string) => ({ label: t(`service.${action}`), color, hidden: (s: Service) => !controllable(s), onClick: (s: Service) => all(action)([s]) });
  return (
    <>
      {q.error && d && <Alert color="orange">{t('common.stale')}</Alert>}
      <ItemList<Service> kind="service" mayCreate={false} rows={d?.services} error={d ? undefined : q.error} id={(s) => s.name} name={(s) => s.title} openLabel={t('service.details')}
        extras={d?.me?.terminal && <Button variant="light" onClick={() => editor.open('terminal', 'root')}>{t('service.terminal')}</Button>}
        bulk={[{ label: t('service.restart'), onClick: all('restart') }, { label: t('service.start'), onClick: all('start') }, { label: t('service.stop'), onClick: all('stop') }]}
        actions={[one('restart'), one('start'), one('stop', 'red')]}
        columns={[
          { key: 'name', title: t('f.name'), card: 'title', filter: 'text', value: (s) => s.title, render: (s) => <TwoLines note={s.purpose}>{s.title}</TwoLines> },
          { key: 'state', title: t('f.status'), card: 'badge', filter: 'select', value: (s) => (!s.probe ? t('service.unwatched') : s.health?.ok ? t('service.running') : t('service.silent')), render: (s) => <ServiceState s={s} /> },
          { key: 'version', title: t('f.version'), card: 'line', value: (s) => d?.versions[s.component] ?? '–' },
          { key: 'address', title: t('service.address'), card: 'line', value: (s) => openUrl(s) ?? (s.port ? `${s.bind}:${s.port}` : '–'), render: (s) => (openUrl(s) ? <span onClick={(e) => e.stopPropagation()}><OutLink href={openUrl(s)!}>{t('common.open')}</OutLink></span> : s.port ? t('service.localOnly', { address: `${s.bind}:${s.port}` }) : '–') },
        ]} />
    </>
  );
}
