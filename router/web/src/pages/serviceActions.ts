import { useTranslation } from 'react-i18next';
import { api, at, reload } from '../app/api';
import { useConfirm } from '../kit/Confirm';
import { eachOf, nameList } from '../kit/notify';

/** These two serve this page: they come last, and their answer is lost when they restart. */
const OWN = ['hub-agent', 'router'];
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Starts, stops or restarts services. Stopping asks first. */
export function useServiceActions() {
  const { t } = useTranslation();
  const confirm = useConfirm();
  return async (action: 'start' | 'stop' | 'restart', names: string[]) => {
    const own = names.some((n) => OWN.includes(n));
    if (action === 'stop' && !await confirm({ title: t('service.stopTitle', { count: names.length }), body: `${nameList(names)}. ${own ? t('service.stopOwn') : t('service.stopHint')}`, confirmLabel: t('service.stop'), danger: true })) return;
    await eachOf([...names.filter((n) => !OWN.includes(n)), ...OWN.filter((n) => names.includes(n))], async (n) => {
      const call = api(`services/${at(n)}/${action}`, {});
      if (action !== 'restart' || !OWN.includes(n)) return call;
      await call.catch(() => {});
      for (let i = 0; i < 20; i++) {
        await wait(1500);
        if (await api('tool-access').then(() => true, () => false)) return;
      }
      throw new Error(t('service.notBack'));
    });
    reload('hub', 'services');
  };
}
