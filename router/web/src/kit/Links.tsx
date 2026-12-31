// src/kit/Links.tsx
import { closestCenter, DndContext, KeyboardSensor, PointerSensor, TouchSensor, useSensor, useSensors } from '@dnd-kit/core';
import { arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { ActionIcon, Autocomplete, Badge, Button, Group, Menu, Paper, Popover, Select, Stack, Text, TextInput, UnstyledButton, type SelectProps } from '@mantine/core';
import { IconArrowDown, IconArrowUp, IconChevronDown, IconGripVertical, IconPencil, IconPlus, IconX } from '@tabler/icons-react';
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useEditor } from './EditorStack';
import { ColorDot } from './parts';

export interface Option { value: string; label: string; color?: string; /** Tells items apart, such as a type. */ hint?: string; /** Can be chosen, but there is nothing to open. */ fixed?: boolean }
const byName = (a: Option, b: Option) => a.label.localeCompare(b.label, undefined, { numeric: true });

/** One linked item: choose it, open it, or make a new one that is chosen after its Save. */
export function PickLink({ kind, options, value, onChange, readOnly, mayCreate = true, free, ...rest }: { kind: string; /** Other names than those of items may be typed. */ free?: boolean; options: Option[]; value?: string; onChange: (id?: string) => void; readOnly?: boolean; mayCreate?: boolean } & Pick<SelectProps, 'label' | 'description' | 'error' | 'placeholder' | 'aria-label'>) {
  const editor = useEditor();
  const { t } = useTranslation();
  return (
    <Group gap="xs" align="flex-start" className="ui-row" wrap="nowrap">
      {free ? <Autocomplete {...rest} disabled={readOnly} style={{ flex: 1 }} data={[...options].sort(byName).map((o) => o.value)} value={value ?? ''} onChange={onChange} />
      : <Select {...rest} searchable clearable disabled={readOnly} style={{ flex: 1 }} data={[...options].sort(byName).map((o) => ({ value: o.value, label: o.label }))} value={value ?? null} onChange={(v) => onChange(v ?? undefined)} />}
      {value && options.some((o) => o.value === value && !o.fixed) && <ActionIcon variant="default" size="lg" aria-label={t('common.open')} title={t('common.open')} onClick={() => editor.open(kind, value)}><IconPencil size={16} /></ActionIcon>}
      {!readOnly && mayCreate && <Button variant="light" leftSection={<IconPlus size={14} />} onClick={() => editor.open(kind, null, (id) => onChange(id))}>{t('links.new')}</Button>}
    </Group>
  );
}

/** Several linked items. `ordered`: the order counts, so rows have a handle, a number and arrows. */
export function LinkList({ kind, options, value, onChange, ordered, readOnly, mayCreate = true, extra }: { kind: string; options: Option[]; value: string[]; onChange: (ids: string[]) => void; ordered?: boolean; readOnly?: boolean; mayCreate?: boolean; /** More fields of the link itself, in its row. */ extra?: (id: string) => ReactNode }) {
  const editor = useEditor();
  const { t } = useTranslation();
  const [find, setFind] = useState('');
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 180, tolerance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const known = new Map(options.map((o) => [o.value, o]));
  const linked = value.map((id): Option => known.get(id) ?? { value: id, label: '…' });
  const rows = ordered ? linked : [...linked].sort(byName);
  const free = options.filter((o) => !value.includes(o.value)).sort(byName);
  const move = (from: number, to: number) => onChange(arrayMove(value, from, to));
  return (
    <div>
      {!readOnly && (
        <Menu position="bottom-start" withinPortal onClose={() => setFind('')}>
          <Menu.Target><Button variant="default" mb="xs" leftSection={<IconPlus size={16} />} rightSection={<IconChevronDown size={14} />}>{t('links.link')}</Button></Menu.Target>
          <Menu.Dropdown mah={320} style={{ overflowY: 'auto' }}>
            {free.length > 8 && <TextInput size="xs" m={4} placeholder={t('links.find')} aria-label={t('links.find')} value={find} onChange={(e) => setFind(e.currentTarget.value)} />}
            {free.filter((o) => o.label.toLowerCase().includes(find.trim().toLowerCase())).map((o) => (
              <Menu.Item key={o.value} leftSection={<ColorDot color={o.color} />} rightSection={o.hint && <Text size="xs" c="dimmed">{o.hint}</Text>} onClick={() => onChange([...value, o.value])}>{o.label}</Menu.Item>
            ))}
            {free.length === 0 && <Menu.Label>{options.length ? t('links.nothingToLink') : t('links.none')}</Menu.Label>}
            {mayCreate && <><Menu.Divider /><Menu.Item leftSection={<IconPlus size={14} />} onClick={() => editor.open(kind, null, (id) => onChange([...value, id]))}>{t('links.createNew')}</Menu.Item></>}
          </Menu.Dropdown>
        </Menu>
      )}
      <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={({ active, over }) => { if (over && over.id !== active.id) move(value.indexOf(String(active.id)), value.indexOf(String(over.id))); }}>
        <SortableContext items={rows.map((o) => o.value)} strategy={verticalListSortingStrategy} disabled={readOnly || !ordered}>
          {rows.map((o, i) => (
            <Row key={o.value} o={o} at={i} last={i === rows.length - 1} ordered={ordered} readOnly={readOnly} extra={extra?.(o.value)}
              onOpen={() => editor.open(kind, o.value)} onMove={(to) => move(i, to)} onRemove={() => onChange(value.filter((x) => x !== o.value))} />
          ))}
        </SortableContext>
      </DndContext>
      {rows.length === 0 && <Text size="sm" c="dimmed">{t('links.empty')}</Text>}
    </div>
  );
}

function Row({ o, at, last, ordered, readOnly, extra, onOpen, onMove, onRemove }: { o: Option; at: number; last: boolean; ordered?: boolean; readOnly?: boolean; extra?: ReactNode; onOpen: () => void; onMove: (to: number) => void; onRemove: () => void }) {
  const { t } = useTranslation();
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: o.value, disabled: readOnly || !ordered });
  return (
    <Paper ref={setNodeRef} withBorder p="xs" mb={6} style={{ transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.6 : 1 }}>
      <Group gap="xs" wrap={extra ? 'wrap' : 'nowrap'}>
        {ordered && <><ActionIcon variant="subtle" color="gray" aria-label={t('links.drag')} disabled={readOnly} style={{ touchAction: 'none', cursor: 'grab' }} {...attributes} {...listeners}><IconGripVertical size={16} /></ActionIcon><Badge variant="light" circle>{at + 1}</Badge></>}
        <ColorDot color={o.color} />
        <UnstyledButton onClick={onOpen} style={{ flex: '1 1 120px', minWidth: 0 }}><Text size="sm" truncate>{o.label}</Text></UnstyledButton>
        {o.hint && <Badge size="sm" variant="light" color="gray" tt="none">{o.hint}</Badge>}
        {extra}
        {!readOnly && (
          <Group gap="xs" wrap="nowrap" ml="auto">
            {ordered && <><ActionIcon variant="subtle" aria-label={t('links.up')} disabled={at === 0} onClick={() => onMove(at - 1)}><IconArrowUp size={16} /></ActionIcon>
              <ActionIcon variant="subtle" aria-label={t('links.down')} disabled={last} onClick={() => onMove(at + 1)}><IconArrowDown size={16} /></ActionIcon></>}
            <ActionIcon variant="subtle" color="red" aria-label={t('links.remove')} onClick={onRemove}><IconX size={16} /></ActionIcon>
          </Group>
        )}
      </Group>
    </Paper>
  );
}

export interface Use { kind: string; id: string; name: string }
/** How many items use this one; a click lists them by kind, and each opens. */
export function UsedBy({ uses }: { uses: Use[] }) {
  const editor = useEditor();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (!uses.length) return <Text size="sm" c="dimmed" span>0</Text>;
  return (
    <Popover opened={open} onChange={setOpen} position="bottom-start" withArrow shadow="md" withinPortal>
      <Popover.Target><Badge component="button" type="button" variant="light" style={{ cursor: 'pointer' }} aria-label={t('links.usedByCount', { count: uses.length })} onClick={(e) => { e.stopPropagation(); setOpen((x) => !x); }}>{uses.length}</Badge></Popover.Target>
      <Popover.Dropdown p="xs" onClick={(e) => e.stopPropagation()}>
        {[...new Set(uses.map((u) => u.kind))].map((k) => (
          <Stack key={k} gap={2}>
            <Text size="xs" c="dimmed">{t(`kind.${k}.many`)}</Text>
            {uses.filter((u) => u.kind === k).map((u) => <Button key={u.id} size="compact-sm" variant="subtle" justify="flex-start" onClick={() => { setOpen(false); editor.open(u.kind, u.id); }}>{u.name}</Button>)}
          </Stack>
        ))}
      </Popover.Dropdown>
    </Popover>
  );
}
