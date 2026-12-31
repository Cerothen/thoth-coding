import { Alert, Button, Group, Stack } from '@mantine/core';
import { IconPlus } from '@tabler/icons-react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { reason } from '../app/api';
import type { Kind } from '../app/data';
import { useConfirm } from './Confirm';
import { DataTable, type Column, type RowAction } from './DataTable';
import { useEditor } from './EditorStack';
import { UsedBy, type Use } from './Links';
import { nameList } from './notify';

interface Props<T> {
  kind: Kind; rows?: T[]; error?: unknown; id: (r: T) => string; name?: (r: T) => string; columns: Column<T>[];
  /** Adds the *Used by* column. */ uses?: (r: T) => Use[];
  mayCreate?: boolean;
  /** Extra buttons, left of New. */ extras?: ReactNode;
  /** Deletes after the question, which says `kind.<kind>.deleteHint`. Not for rows that `keep` holds. */
  onDelete?: (rows: T[]) => Promise<unknown>; keep?: (r: T) => boolean;
  actions?: RowAction<T>[]; quick?: (r: T) => RowAction<T> | undefined;
  /** The window that changes several at once; its id is their ids, one a line. */
  bulkEditor?: string; bulk?: { label: string; onClick: (rows: T[]) => void }[]; empty?: string; /** Instead of Edit, for people or items that only show something. */ openLabel?: string;
}
/** The list page of a kind: new, open, change several, delete with question, used by. */
export function ItemList<T>({ kind, rows, error, id, name = id, columns, uses, mayCreate = true, extras, onDelete, keep, actions = [], quick, bulkEditor, bulk = [], empty, openLabel }: Props<T>) {
  const { t } = useTranslation();
  const editor = useEditor(), confirm = useConfirm();
  const remove = async (all: T[]) => {
    const gone = all.filter((r) => !keep?.(r));
    if (gone.length && await confirm({
      title: t(`kind.${kind}.delete`, { count: gone.length }), body: `${nameList(gone.map(name))}. ${t(`kind.${kind}.deleteHint`)}`,
      list: uses && gone.flatMap(uses).map((u) => `${u.name} (${t(`kind.${u.kind}.many`)})`), listTitle: t('confirm.removedFrom'),
      confirmLabel: t('common.delete'), danger: true,
    })) await onDelete!(gone);
  };
  const used: Column<T> = { key: 'used', title: t('links.usedBy'), card: 'line', value: (r) => uses!(r).length, render: (r) => <UsedBy uses={uses!(r)} /> };
  return (
    <Stack>
      {(mayCreate || extras) && (
        <Group justify="space-between">
          <Group gap="xs">{extras}</Group>
          {mayCreate && <Button leftSection={<IconPlus size={16} />} onClick={() => editor.open(kind, null)}>{t(`kind.${kind}.new`)}</Button>}
        </Group>
      )}
      {!!error && <Alert color="red" title={t('common.notLoaded')}>{reason(error)}</Alert>}
      <DataTable rows={rows ?? []} loading={!rows && !error} id={id} columns={uses ? [...columns, used] : columns} empty={empty} quick={quick} openLabel={openLabel}
        onOpen={(r) => editor.open(kind, id(r))} onBulkDelete={onDelete && ((r) => void remove(r))}
        bulk={[...(bulkEditor ? [{ label: t('common.edit'), onClick: (r: T[]) => editor.open(bulkEditor, r.map(id).join('\n')) }] : []), ...bulk]}
        actions={[...actions, ...(onDelete ? [{ label: t('common.delete'), color: 'red', hidden: keep, onClick: (r: T) => void remove([r]) }] : [])]} />
    </Stack>
  );
}
