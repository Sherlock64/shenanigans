import { Plus, X } from 'lucide-react'
import { cn } from '@/lib/utils'
import { type Channel, dmLabel } from '@/api'
import { Avatar } from './Avatar'

type Props = {
  channels: Channel[]
  active: string | null
  me: string
  onSelect: (name: string) => void
  onNewChannel: () => void
  onNewDm: () => void
  onRemove: (c: Channel) => void
}

export function Sidebar({ channels, active, me, onSelect, onNewChannel, onNewDm, onRemove }: Props) {
  const rooms = channels.filter((c) => c.kind === 'channel')
  const dms = channels.filter((c) => c.kind === 'dm')
  return (
    <aside className="overflow-y-auto border-r border-[var(--line)] bg-[rgba(12,17,27,.7)] px-2.5 py-3.5">
      <Section title="Channels" onAdd={onNewChannel} addLabel="Create a channel" />
      {rooms.map((c) => (
        <Item
          key={c.name}
          c={c}
          active={active === c.name}
          onSelect={onSelect}
          onRemove={c.name === 'general' ? undefined : onRemove}
          removeLabel={`Remove channel ${c.name}`}
        >
          <span className="w-3 text-center text-[var(--faint)]">#</span>
          <span className="min-w-0 break-words">{c.name}</span>
        </Item>
      ))}
      <Section title="Direct messages" onAdd={onNewDm} addLabel="Start a DM" />
      {dms.length === 0 && <p className="px-2 text-xs text-[var(--faint)]">No DMs yet</p>}
      {dms.map((c) => {
        const other = dmLabel(c, me)
        return (
          <Item
            key={c.name}
            c={c}
            active={active === c.name}
            onSelect={onSelect}
            onRemove={onRemove}
            removeLabel={`Remove DM with ${other}`}
          >
            <Avatar name={other} className="size-[18px] rounded-[5px] text-[9px]" />
            <span className="min-w-0 break-words">{other}</span>
          </Item>
        )
      })}
    </aside>
  )
}

function Section({ title, onAdd, addLabel }: { title: string; onAdd: () => void; addLabel: string }) {
  return (
    <div className="flex items-center justify-between px-2 pt-3 pb-1.5 text-[10px] tracking-[.14em] text-[var(--faint)] uppercase first:pt-1">
      {title}
      <button
        onClick={onAdd}
        aria-label={addLabel}
        title={addLabel}
        className="grid size-[18px] place-items-center rounded-[5px] border border-[var(--line2)] text-[var(--dim)] hover:text-white"
      >
        <Plus className="size-3" />
      </button>
    </div>
  )
}

function Item({
  c,
  active,
  onSelect,
  onRemove,
  removeLabel,
  children,
}: {
  c: Channel
  active: boolean
  onSelect: (n: string) => void
  onRemove?: (c: Channel) => void
  removeLabel: string
  children: React.ReactNode
}) {
  const unread = !active && (c.unread ?? 0) > 0
  return (
    <div className="flex items-center gap-1">
      <button
        onClick={() => onSelect(c.name)}
        className={cn(
          'mb-px flex w-full min-w-0 items-center gap-2 rounded-md px-2 py-[5px] text-left text-[13px] text-[var(--dim)] hover:bg-white/[.03]',
          unread && 'font-semibold text-[var(--text)]',
          active &&
            'bg-[linear-gradient(90deg,rgba(34,211,238,.14),rgba(34,211,238,.02))] text-white shadow-[inset_2px_0_0_var(--cyan)]',
        )}
      >
        {children}
        {unread && (
          <span className="ml-auto rounded-full bg-[var(--cyan)] px-1.5 text-[10px] font-bold text-[#04121a]">
            {c.unread}
          </span>
        )}
      </button>
      {onRemove && (
        <button
          onClick={() => onRemove(c)}
          title={removeLabel}
          aria-label={removeLabel}
          className="rounded-md p-1 text-[var(--dim)] hover:text-[var(--red)]"
        >
          <X className="size-4" />
        </button>
      )}
    </div>
  )
}
