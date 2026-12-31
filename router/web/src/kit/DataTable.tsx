// src/kit/DataTable.tsx
import { ActionIcon, Badge, Button, Card, Center, Checkbox, CloseButton, Group, Loader, Menu, Pagination, Select, Stack, Text, TextInput } from '@mantine/core';
import { useLocalStorage, useMediaQuery } from '@mantine/hooks';
import { IconDotsVertical, IconFilter } from '@tabler/icons-react';
import { DataTable as Table, type DataTableSortStatus } from 'mantine-datatable';
import { useMemo, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { download } from './format';

export interface Column<T> {
  key: string;
  /** Already translated, like every text a kit component is given. */
  title: string;
  /** Plain value for sorting and filtering. */
  value: (row: T) => string | number | null | undefined;
  render?: (row: T) => ReactNode;
  filter?: 'text' | 'select';
  /** What the column becomes in the cards of a small screen; without it, it is left out there. */
  card?: 'title' | 'badge' | 'line';
  /** Reports: this column is summed up in the last row. */
  total?: (n: number) => string;
  noSort?: boolean;
}
export interface RowAction<T> { label: string; icon?: ReactNode; color?: string; onClick: (row: T) => void; hidden?: (row: T) => boolean }
interface Props<T> {
  rows: T[]; columns: Column<T>[]; id: (row: T) => string; loading?: boolean; empty?: string;
  onOpen?: (row: T) => void; openLabel?: string; actions?: RowAction<T>[];
  /** A second button for some rows, such as the way out of a problem. */ quick?: (row: T) => RowAction<T> | undefined;
  /** A report: pages, totals and a CSV file of this name, instead of tick boxes. */ report?: string;
  /** The column to sort by at first; -name for the highest first. */ sort?: string;
  /** Either one turns on the tick boxes. */
  bulk?: { label: string; onClick: (rows: T[]) => void }[]; onBulkDelete?: (rows: T[]) => void;
}
const cmp = (a: unknown, b: unknown) => (typeof a === 'number' && typeof b === 'number' ? a - b : String(a ?? '').localeCompare(String(b ?? ''), undefined, { numeric: true }));

/** The one table for every list. */
export function DataTable<T>(p: Props<T>) {
  const { t } = useTranslation();
  const small = useMediaQuery('(max-width: 62em)');
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sort, setSort] = useState<DataTableSortStatus<T>>({ columnAccessor: p.sort?.replace('-', '') ?? p.columns[0].key, direction: p.sort?.startsWith('-') ? 'desc' : 'asc' });
  const [ticked, setTicked] = useState<string[]>([]);
  const [page, setPage] = useState(1), [size, setSize] = useLocalStorage({ key: 'rows-per-page', defaultValue: 25, getInitialValueInEffect: false });
  const col = (k: string) => p.columns.find((c) => c.key === k);
  const rows = useMemo(() => {
    const kept = p.rows.filter((r) => Object.entries(filters).every(([k, f]) => {
      const v = String(col(k)?.value(r) ?? '');
      return !f || (col(k)?.filter === 'select' ? v === f : v.toLowerCase().includes(f.toLowerCase()));
    }));
    const by = col(String(sort.columnAccessor));
    return by ? kept.sort((a, b) => (sort.direction === 'asc' ? 1 : -1) * cmp(by.value(a), by.value(b))) : kept;
  }, [p.rows, p.columns, filters, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / size)), on = Math.min(page, pages);
  const paged = p.report ? rows.slice((on - 1) * size, on * size) : rows;
  const sums = p.columns.map((c) => (c.total && rows.length ? c.total(rows.reduce((n, r) => n + Number(c.value(r) ?? 0), 0)) : null));
  const selectable = !!p.onBulkDelete || !!p.bulk?.length;
  const chosen = p.rows.filter((r) => ticked.includes(p.id(r)));
  const active = Object.entries(filters).filter(([, v]) => v);
  const set = (k: string, v: string) => setFilters((f) => ({ ...f, [k]: v }));

  const control = (c: Column<T>) => (c.filter === 'select'
    ? <Select size="xs" clearable data={[...new Set(p.rows.map((r) => String(c.value(r) ?? '')))].filter(Boolean).sort(cmp)} value={filters[c.key] || null} onChange={(v) => set(c.key, v ?? '')} placeholder={c.title} aria-label={c.title} />
    : <TextInput size="xs" value={filters[c.key] ?? ''} onChange={(e) => set(c.key, e.currentTarget.value)} placeholder={c.title} aria-label={c.title} />);
  const buttons = (row: T) => {
    const more = (p.actions ?? []).filter((a) => !a.hidden?.(row));
    return (
      <Group gap={4} wrap="nowrap" justify="flex-end" onClick={(e) => e.stopPropagation()}>
        {p.quick?.(row) && <Button size="compact-sm" onClick={() => p.quick!(row)!.onClick(row)}>{p.quick(row)!.label}</Button>}
        {p.onOpen && <Button size="compact-sm" variant="light" onClick={() => p.onOpen!(row)}>{p.openLabel ?? t('common.edit')}</Button>}
        {more.length > 0 && (
          <Menu position="bottom-end" withinPortal>
            <Menu.Target><ActionIcon variant="subtle" aria-label={t('common.moreActions')}><IconDotsVertical size={16} /></ActionIcon></Menu.Target>
            <Menu.Dropdown>{more.map((a) => <Menu.Item key={a.label} color={a.color} leftSection={a.icon} onClick={() => a.onClick(row)}>{a.label}</Menu.Item>)}</Menu.Dropdown>
          </Menu>
        )}
      </Group>
    );
  };
  const toolbar = (active.length > 0 || chosen.length > 0) && (
    <Group gap="md" mb="xs">
      {chosen.length > 0 && (
        <Group gap="xs">
          <Text size="sm">{t('common.selected', { count: chosen.length })}</Text>
          {p.bulk?.map((b) => <Button key={b.label} size="compact-sm" variant="light" onClick={() => b.onClick(chosen)}>{b.label}</Button>)}
          {p.onBulkDelete && <Button size="compact-sm" variant="light" color="red" onClick={() => p.onBulkDelete!(chosen)}>{t('common.delete')}</Button>}
          <Button size="compact-sm" variant="subtle" onClick={() => setTicked([])}>{t('common.clearSelection')}</Button>
        </Group>
      )}
      {active.length > 0 && (
        <Group gap="xs">
          <IconFilter size={14} />
          {active.map(([k, v]) => <Badge key={k} variant="light" rightSection={<CloseButton size={12} aria-label={t('common.clear')} onClick={() => set(k, '')} />}>{col(k)?.title}: {v}</Badge>)}
          <Button size="compact-xs" variant="subtle" onClick={() => setFilters({})}>{t('common.clearAll')}</Button>
        </Group>
      )}
    </Group>
  );
  const csv = () => {
    const cell = (v: unknown) => { const x = String(v ?? ''); return /[",\n]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x; };
    // A quote before what a spreadsheet would take for a formula.
    const safe = (v: unknown) => (typeof v === 'string' && /^[=+\-@]/.test(v) ? `'${v}` : v);
    download(`${p.report}.csv`, [p.columns.map((c) => cell(c.title)), ...rows.map((r) => p.columns.map((c) => cell(safe(c.value(r)))))].map((l) => l.join(',')).join('\n'), 'text/csv');
  };
  const foot = p.report && rows.length > 0 && (
    <Group justify="space-between" mt="xs">
      <Button size="compact-sm" variant="light" onClick={csv}>{t('common.csv')}</Button>
      <Group gap="xs">
        <Text size="sm" c="dimmed">{t('common.rows', { count: rows.length })}</Text>
        <Select size="xs" w={90} aria-label={t('common.perPage')} allowDeselect={false} data={['10', '25', '50', '100', '250']} value={String(size)} onChange={(v) => setSize(Number(v))} />
        {pages > 1 && <Pagination size="sm" total={pages} value={on} onChange={setPage} getControlProps={(c) => ({ 'aria-label': c === 'next' ? t('common.next') : t('common.previous') })} />}
      </Group>
    </Group>
  );
  const nothing = <Text size="sm" c="dimmed" ta="center" py="md">{p.empty ?? t('common.empty')}</Text>;
  const show = (c: Column<T>, r: T) => (c.render ? c.render(r) : String(c.value(r) ?? ''));

  if (small) {
    const title = p.columns.find((c) => c.card === 'title') ?? p.columns[0], badge = p.columns.find((c) => c.card === 'badge');
    return (
      <Stack gap="xs">
        <Group gap="xs">{p.columns.filter((c) => c.filter).map((c) => <div key={c.key} style={{ flex: '1 1 140px' }}>{control(c)}</div>)}</Group>
        {toolbar}
        {rows.length === 0 && (p.loading ? <Center py="md"><Loader size="sm" /></Center> : nothing)}
        {paged.map((r) => (
          <Card key={p.id(r)} withBorder padding="sm" onClick={() => p.onOpen?.(r)} style={{ cursor: p.onOpen && 'pointer' }}>
            <Group gap="sm" wrap="nowrap" align="flex-start">
              {selectable && <Checkbox aria-label={t('common.select')} checked={ticked.includes(p.id(r))} onClick={(e) => e.stopPropagation()} onChange={(e) => setTicked(e.currentTarget.checked ? [...ticked, p.id(r)] : ticked.filter((x) => x !== p.id(r)))} />}
              <Stack gap={4} style={{ minWidth: 0, flex: 1 }}>
                <Group justify="space-between" gap="xs" align="flex-start"><Text fw={600} component="div" style={{ minWidth: 0, flex: '1 1 140px', overflowWrap: 'anywhere' }}>{show(title, r)}</Text>{badge && show(badge, r)}</Group>
                {p.columns.filter((c) => c.card === 'line').map((c) => <Group key={c.key} gap={6} wrap="nowrap" align="baseline"><Text size="sm" c="dimmed" style={{ flexShrink: 0 }}>{c.title}:</Text><Text size="sm" component="div" style={{ minWidth: 0, overflowWrap: 'anywhere' }}>{show(c, r)}</Text></Group>)}
                {buttons(r)}
              </Stack>
            </Group>
          </Card>
        ))}
        {foot}
      </Stack>
    );
  }
  return (
    <div>
      {toolbar}
      <Table<T>
        withTableBorder borderRadius="md" striped stripedColor="color-mix(in srgb, var(--app-page) 50%, var(--mantine-color-body))" highlightOnHover pinFirstColumn pinLastColumn
        minHeight={rows.length ? undefined : 150} fetching={p.loading} customLoader={<Loader size="sm" />} emptyState={p.loading ? <span /> : nothing}
        records={paged} idAccessor={(r) => p.id(r)} sortStatus={sort} onSortStatusChange={setSort}
        selectedRecords={selectable ? chosen : undefined} onSelectedRecordsChange={selectable ? (r) => setTicked(r.map(p.id)) : undefined}
        onRowClick={p.onOpen ? ({ record }) => p.onOpen!(record) : undefined}
        columns={[
          ...p.columns.map((c, i) => ({ accessor: c.key, title: c.title, sortable: !c.noSort, footer: sums.some(Boolean) ? (i === 0 ? t('common.total') : sums[i]) : undefined, render: (r: T) => show(c, r), filter: c.filter && control(c), filtering: !!filters[c.key] })),
          ...(p.onOpen || p.quick || p.actions?.length ? [{ accessor: '__actions', title: '', width: p.quick ? 210 : 130, textAlign: 'right' as const, render: buttons }] : []),
        ]}
      />
      {foot}
    </div>
  );
}
