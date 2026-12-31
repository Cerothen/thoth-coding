// src/app/Shell.tsx
import { ActionIcon, AppShell, Avatar, Badge, Breadcrumbs, Burger, Group, Menu, NavLink, ScrollArea, Stack, Tabs, Text, Title } from '@mantine/core';
import { useDisclosure, useDocumentTitle } from '@mantine/hooks';
import { IconLogout, IconSearch, IconUserCog } from '@tabler/icons-react';
import { Outlet, useLocation, useNavigate, useParams } from '@tanstack/react-router';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { HelpLink, HelpTopic } from '../help/help';
import { pageHelp } from '../help/topics';
import { EditorStack } from '../kit/EditorStack';
import { useHub } from './data';
import { Logo } from './Logo';
import { Palette } from './Palette';
import { useTroubles } from './troubles';
import { can, pageById, tree } from './tree';

const APP = 'Thoth Hub', HUB = 'hub';

export function Shell() {
  const { t } = useTranslation();
  const [open, { toggle, close }] = useDisclosure(false);
  const [search, setSearch] = useState(false);
  const nav = useNavigate(), me = useHub().data?.me, name = me?.user ?? '', troubles = useTroubles();
  const at = useParams({ strict: false }) as { page?: string; tab?: string };
  const inHelp = /^\/help(\/|$)/.test(useLocation().pathname);
  const count = (id: string) => troubles.filter((x) => x.page === id).length;
  const page = pageById(inHelp ? 'help' : at.page ?? 'overview');
  const crumbs = [page?.label, page?.tabs?.find((x) => x.id === at.tab)?.label].filter((x) => !!x).map((x) => t(x!));
  useDocumentTitle([...crumbs].reverse().concat(APP).join(' · '));
  return (
    <AppShell header={{ height: 52 }} navbar={{ width: 230, breakpoint: 'sm', collapsed: { mobile: !open } }} padding="md" styles={{ main: { background: 'var(--app-page)' } }}>
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap" style={{ minWidth: 0 }}>
            <Burger opened={open} onClick={toggle} hiddenFrom="sm" size="sm" aria-label={t('common.menu')} />
            <Group visibleFrom="sm" w={206} gap={8} align="center" role="img" aria-label={APP}><Logo /><Text c="dimmed" ff="heading" fz={20} lh={1} aria-hidden>{HUB}</Text></Group>
            <Breadcrumbs>{crumbs.map((c, i) => <Text key={c} size="sm" fw={i === crumbs.length - 1 ? 600 : undefined}>{c}</Text>)}</Breadcrumbs>
          </Group>
          <Group gap="xs" wrap="nowrap">
            <ActionIcon variant="subtle" aria-label={t('search.open')} title="Ctrl+K" onClick={() => setSearch(true)}><IconSearch size={18} /></ActionIcon>
            <Menu position="bottom-end">
              <Menu.Target><ActionIcon variant="subtle" aria-label={t('common.account')}><Avatar size="sm" radius="xl">{name.slice(0, 1).toUpperCase()}</Avatar></ActionIcon></Menu.Target>
              <Menu.Dropdown>
                <Menu.Label>{name && t('common.signedInAs', { name })}</Menu.Label>
                <Menu.Item leftSection={<IconUserCog size={14} />} onClick={() => void nav({ to: '/$page/$tab', params: { page: 'settings', tab: 'personal' } })}>{t('tabs.personal')}</Menu.Item>
                {me?.method !== 'forward_auth' && <Menu.Item leftSection={<IconLogout size={14} />} onClick={() => void fetch('hub/logout', { method: 'POST' }).finally(() => location.reload())}>{t('common.signOut')}</Menu.Item>}
              </Menu.Dropdown>
            </Menu>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs">
        <ScrollArea>
          {tree.map((g) => {
            const pages = g.pages.filter((p) => can(p.perm));
            return pages.length > 0 && (
              <div key={g.id}>
                {g.label && <Text size="xs" c="dimmed" tt="uppercase" px="sm" pt="sm" pb={4}>{t(g.label)}</Text>}
                {pages.map((p) => <NavLink key={p.id} component="button" label={t(p.label)} leftSection={<p.icon size={18} />} rightSection={count(p.id) > 0 && <Badge size="sm" color="red" aria-label={t('common.problems', { count: count(p.id) })}>{count(p.id)}</Badge>} active={page?.id === p.id} onClick={() => { close(); void nav({ to: '/$page', params: { page: p.id } }); }} />)}
              </div>
            );
          })}
        </ScrollArea>
      </AppShell.Navbar>
      <AppShell.Main><EditorStack><Outlet /><Palette opened={search} setOpened={setSearch} /></EditorStack></AppShell.Main>
    </AppShell>
  );
}

/** A page of the tree: title, help and tabs. */
export function PageView() {
  const { t } = useTranslation();
  const at = useParams({ strict: false }) as { page?: string; tab?: string };
  const nav = useNavigate();
  const page = pageById(at.page ?? '');
  if (!page || !can(page.perm)) return <Title order={3}>{t('common.notFound')}</Title>;
  const tabs = (page.tabs ?? []).filter((x) => can(x.perm));
  const tab = tabs.find((x) => x.id === at.tab) ?? tabs[0];
  const Body = tab?.render ?? page.render;
  return (
    <Stack>
      <Group justify="space-between" wrap="nowrap">
        <Title order={2}>{t(page.label)}</Title>
        <HelpLink to={pageHelp(page.id, tab?.id)} />
      </Group>
      {tab && (
        <Tabs value={tab.id} onChange={(v) => v && void nav({ to: '/$page/$tab', params: { page: page.id, tab: v } })}>
          <Tabs.List style={{ overflowX: 'auto', flexWrap: 'nowrap' }}>{tabs.map((x) => <Tabs.Tab key={x.id} value={x.id}>{t(x.label)}</Tabs.Tab>)}</Tabs.List>
        </Tabs>
      )}
      <HelpTopic value={pageHelp(page.id, tab?.id)}>{Body && <Body key={tab?.id} />}</HelpTopic>
    </Stack>
  );
}
