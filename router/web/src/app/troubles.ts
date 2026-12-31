import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useHub, useMcp } from './data';

/** Something that needs somebody: what, on which page, and the kind and id of the item that helps. */
export interface Trouble { id: string; page: string; text: string; /** The words of the program. */ detail?: string; kind?: string; item?: string; fix: 'service' | 'reauth' | 'alias' | 'gpu' | 'mcp' }

/** All problems the Hub knows of, for the overview and the counts in the sidebar. */
export function useTroubles(): Trouble[] {
  const { t } = useTranslation();
  const hub = useHub().data, mcp = useMcp().data;
  return useMemo(() => [
    ...(hub?.services ?? []).filter((s) => s.probe && !s.health?.ok).map((s): Trouble => ({ id: `s:${s.name}`, page: 'services', text: t('trouble.service', { name: s.title }), kind: 'service', item: s.name, fix: 'service' })),
    ...(hub?.credentials.providers ?? []).filter((p) => p.state === 'failing' || p.state === 'expiring').map((p): Trouble => ({ id: `p:${p.name}`, page: 'providers', text: p.state === 'failing' ? t('trouble.providerFailing', { name: p.name }) : t('trouble.providerExpiring', { name: p.name }), detail: p.last_error, kind: 'provider', item: p.name, fix: 'reauth' })),
    ...(hub?.aliases ?? []).filter((a) => !a.targets.length).map((a): Trouble => ({ id: `a:${a.name}`, page: 'routing', text: t('trouble.alias', { name: a.name }), kind: 'alias', item: a.name, fix: 'alias' })),
    ...(hub?.health.gpu && hub.health.ollama_loaded?.some((m) => m.gpu_pct === 0) ? [{ id: 'gpu', page: 'services', text: t('trouble.gpu'), kind: 'service', item: 'ollama', fix: 'gpu' } satisfies Trouble] : []),
    ...(mcp?.servers ?? []).filter((m) => m.state === 'failing').map((m): Trouble => ({ id: `m:${m.name}`, page: 'mcp', text: t('trouble.mcp', { name: m.name }), kind: 'mcp', item: m.name, fix: 'mcp' })),
  ], [hub, mcp, t]);
}
