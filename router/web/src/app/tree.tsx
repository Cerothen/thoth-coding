import { IconChartBar, IconCloud, IconGauge, IconHelpCircle, IconHistory, IconKey, IconLayoutDashboard, IconPlug, IconRobot, IconRoute, IconServer, IconSettings } from '@tabler/icons-react';
import type { ComponentType } from 'react';
import { tk } from '../i18n';
import { AccessList } from '../pages/Access';
import '../pages/AccessEditor';
import '../pages/AgentEditor';
import { AgentList } from '../pages/Agents';
import '../pages/AliasEditor';
import '../pages/BulkEditors';
import { Clients } from '../pages/Clients';
import { Coordinator } from '../pages/Coordinator';
import { Keys } from '../pages/Keys';
import { Limits } from '../pages/Limits';
import '../pages/live/Browser';
import '../pages/live/Chat';
import '../pages/live/Debug';
import '../pages/live/Job';
import '../pages/live/Terminal';
import { McpList } from '../pages/Mcp';
import '../pages/McpEditor';
import { Overview } from '../pages/Overview';
import { Causes, LocalCalls, ModelSpeeds, SettingSpeeds } from '../pages/Performance';
import '../pages/ProviderEditor';
import '../pages/ProviderModels';
import { ProviderList } from '../pages/Providers';
import { Requests } from '../pages/Requests';
import { AliasList } from '../pages/Routing';
import { Running } from '../pages/Running';
import '../pages/ServiceDetails';
import { Services } from '../pages/Services';
import { Sessions } from '../pages/Sessions';
import { Alerts, Personal, Support, Updates } from '../pages/Settings';
import { SignIn } from '../pages/SignIn';
import { ThothMcpList } from '../pages/ThothMcp';
import { Today, Tokens, Tools } from '../pages/Usage';
import type { Kind } from './data';

/**
 * The map of the whole Hub. Sidebar, tabs, breadcrumbs, permissions and the Ctrl+K palette are made
 * from it. What isn't here can't be found. Labels are keys of the catalogue, not text.
 */
/** One setting or field; `<Option id>` marks its place on the page or in the editor. */
export interface Opt { id: string; label: string; perm?: string }
export interface Tab { id: string; label: string; render: ComponentType; perm?: string; options?: Opt[] }
export interface Page { id: string; label: string; icon: ComponentType<{ size?: number }>; perm?: string; render?: ComponentType; tabs?: Tab[]; options?: Opt[] }
export interface PageGroup { id: string; label?: string; pages: Page[] }

export const tree: PageGroup[] = [
  { id: 'main', pages: [
    { id: 'overview', label: tk('nav.overview'), icon: IconLayoutDashboard, render: Overview },
    { id: 'history', label: tk('nav.history'), icon: IconHistory, tabs: [
      { id: 'running', label: tk('tabs.running'), render: Running },
      { id: 'sessions', label: tk('tabs.sessions'), render: Sessions },
      { id: 'requests', label: tk('tabs.requests'), render: Requests },
    ] },
    { id: 'usage', label: tk('nav.usage'), icon: IconChartBar, tabs: [
      { id: 'limits', label: tk('tabs.limits'), render: Limits },
      { id: 'today', label: tk('tabs.today'), render: Today },
      { id: 'tokens', label: tk('tabs.tokens'), render: Tokens },
      { id: 'tools', label: tk('tabs.tools'), render: Tools },
    ] },
    { id: 'performance', label: tk('nav.performance'), icon: IconGauge, tabs: [
      { id: 'causes', label: tk('tabs.causes'), render: Causes },
      { id: 'models', label: tk('tabs.modelSpeeds'), render: ModelSpeeds },
      { id: 'settings', label: tk('tabs.settingSpeeds'), render: SettingSpeeds },
      { id: 'calls', label: tk('tabs.localCalls'), render: LocalCalls },
    ] },
  ] },
  { id: 'models', label: tk('nav.models'), pages: [
    { id: 'providers', label: tk('nav.providers'), icon: IconCloud, render: ProviderList },
    { id: 'routing', label: tk('nav.routing'), icon: IconRoute, tabs: [
      { id: 'aliases', label: tk('tabs.aliases'), render: AliasList },
      { id: 'coordinator', label: tk('tabs.coordinator'), render: Coordinator, options: [{ id: 'model', label: tk('f.localModel') }, { id: 'context', label: tk('f.context') }] },
    ] },
    { id: 'agents', label: tk('nav.agents'), icon: IconRobot, tabs: [
      { id: 'list', label: tk('tabs.agents'), render: AgentList },
      { id: 'access', label: tk('tabs.access'), render: AccessList },
    ] },
    { id: 'mcp', label: tk('nav.mcp'), icon: IconPlug, tabs: [
      { id: 'servers', label: tk('tabs.servers'), render: McpList },
      { id: 'thoth', label: tk('tabs.thothMcp'), render: ThothMcpList },
    ] },
  ] },
  { id: 'system', label: tk('nav.system'), pages: [
    { id: 'services', label: tk('nav.services'), icon: IconServer, render: Services },
    { id: 'clients', label: tk('nav.clients'), icon: IconKey, tabs: [
      { id: 'connect', label: tk('tabs.connect'), render: Clients },
      { id: 'keys', label: tk('tabs.keys'), render: Keys, options: [{ id: 'new-key', label: tk('f.newKey') }] },
    ] },
    { id: 'settings', label: tk('nav.settings'), icon: IconSettings, tabs: [
      { id: 'personal', label: tk('tabs.personal'), render: Personal, options: [{ id: 'theme', label: tk('f.theme') }] },
      { id: 'sign-in', label: tk('tabs.signIn'), render: SignIn, options: [
        { id: 'oidc', label: tk('f.oidc') }, { id: 'issuer', label: tk('f.issuer') }, { id: 'allowed', label: tk('f.allowedUsers') },
        { id: 'password', label: tk('f.passwordLogin') }, { id: 'openwebui', label: tk('f.openwebui') },
      ] },
      { id: 'updates', label: tk('tabs.updates'), render: Updates, options: [{ id: 'update', label: tk('f.update') }] },
      { id: 'alerts', label: tk('tabs.alerts'), render: Alerts },
      { id: 'debug', label: tk('tabs.debug'), render: Support, options: [{ id: 'report', label: tk('f.report') }] },
    ] },
    // The router shows the articles (help/HelpPage).
    { id: 'help', label: tk('nav.help'), icon: IconHelpCircle },
  ] },
];

/** The kinds of items: who may see and make them, and the options in their editor. */
export interface KindDef { id: Kind; viewPerm?: string; /** false: they come from elsewhere. */ mayCreate?: boolean; options: Opt[] }
export const kinds: KindDef[] = [
  { id: 'provider', options: [{ id: 'enabled', label: tk('f.enabled') }, { id: 'tier', label: tk('f.tier') }, { id: 'weight', label: tk('f.weight') }, { id: 'privacy', label: tk('f.privacy') }, { id: 'prices', label: tk('f.prices') }] },
  { id: 'alias', options: [{ id: 'served', label: tk('f.servedBy') }, { id: 'targets', label: tk('f.targets') }, { id: 'escalate', label: tk('f.escalate') }] },
  { id: 'agent', options: [{ id: 'agent-model', label: tk('f.model') }] },
  { id: 'access', options: [] },
  { id: 'mcp', options: [] },
  { id: 'thothmcp', mayCreate: false, options: [] },
  { id: 'service', mayCreate: false, options: [{ id: 'network', label: tk('f.network') }, { id: 'secrets', label: tk('f.secrets') }] },
];

/** Old addresses, #providers and the like, that people kept. */
export const OLD: Record<string, string> = { application: 'settings/updates', updates: 'settings/updates', 'thoth-mcp': 'mcp/thoth' };
export const pageById = (id: string) => tree.flatMap((g) => g.pages).find((p) => p.id === id);
/** Whoever is signed in to the Hub may do everything; the terminal has a switch of its own on the server. */
export const can = (perm?: string) => !perm;
