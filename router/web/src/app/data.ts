import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import type { Use } from '../kit/Links';
import { api, hubJson } from './api';
import type { Access, Agents, Hub, Mcp, RouterKey, Routing, ThothMcp } from './types';

/** One answer of the API, kept under the first part of its path. */
export const useApi = <T,>(key: string, path: string, o: { every?: number | false; enabled?: boolean } = {}) =>
  useQuery({ queryKey: [key, path], queryFn: ({ signal }) => api<T>(path, undefined, signal), refetchInterval: o.every ?? false, enabled: o.enabled });

export const useHub = () => useQuery({ queryKey: ['hub'], queryFn: () => hubJson<Hub>(), refetchInterval: 15_000 });
export const useRouting = (enabled = true) => useApi<Routing>('routing', 'routing', { enabled });
export const useAgents = (enabled = true) => useApi<Agents>('agents', 'agents', { enabled });
export const useAccess = (enabled = true) => useApi<Access>('access', 'tool-access', { enabled });
export const useMcp = (enabled = true) => useApi<Mcp>('mcp', 'mcp', { enabled });
export const useThothMcp = (enabled = true) => useApi<ThothMcp>('thothmcp', 'thoth-mcp/access', { enabled });
export const useKeys = (reveal: boolean) => useApi<{ keys: RouterKey[] }>('keys', `keys${reveal ? '?reveal=true' : ''}`);

/** Everybody: the entry of a list of settings that all others start from. */
export const EVERY_CLIENT = '(everyone)';
export const splitAccess = (id: string) => [id.slice(0, id.indexOf(':')), id.slice(id.indexOf(':') + 1)] as ['default' | 'models' | 'agents', string];

export type Kind = 'provider' | 'alias' | 'agent' | 'access' | 'mcp' | 'thothmcp' | 'service';
export interface Item { id: string; name: string }
const named = (names: string[] = []): Item[] => names.map((name) => ({ id: name, name }));

/** The items of every kind by name, for the search. */
export function useItems(enabled: boolean): Record<Kind, Item[]> {
  const hub = useHub().data, routing = useRouting(enabled).data, agents = useAgents(enabled).data, access = useAccess(enabled).data, mcp = useMcp(enabled).data, own = useThothMcp(enabled).data;
  return useMemo(() => ({
    provider: named(hub?.credentials.providers.map((p) => p.name)),
    alias: named(routing?.editor.aliases.map((a) => a.name)),
    agent: named(agents?.agents.filter((a) => !a.removed).map((a) => a.name)),
    access: access ? [access.coordinator, ...Object.keys(access.settings.models).filter((m) => m !== access.coordinator)].map((m) => ({ id: `models:${m}`, name: m })) : [],
    mcp: named(mcp?.servers?.map((m) => m.name)),
    thothmcp: named(own?.clients),
    service: hub?.services.map((s) => ({ id: s.name, name: s.title })) ?? [],
  }), [hub, routing, agents, access, mcp, own]);
}

/** Which aliases use a provider; which aliases and sub-agents use an alias. */
export function useUses() {
  const routing = useRouting().data, agents = useAgents().data;
  return useMemo(() => (kind: 'provider' | 'alias', name: string): Use[] => {
    const use = (k: Kind, n: string): Use => ({ kind: k, id: n, name: n }), aliases = routing?.editor.aliases ?? [];
    return kind === 'provider'
      ? aliases.filter((a) => a.targets.some((t) => t.provider === name)).map((a) => use('alias', a.name))
      : [...aliases.filter((a) => a.escalate_to === name).map((a) => use('alias', a.name)), ...(agents?.agents ?? []).filter((a) => !a.removed && a.model === name).map((a) => use('agent', a.name))];
  }, [routing, agents]);
}
