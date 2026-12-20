import { Plus } from 'lucide-react'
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
}

export function Sidebar({ channels, active, me, onSelect, onNewChannel, onNewDm }: Props) {
  const rooms = channels.filter((c) => c.kind === 'channel')
  const dms = channels.filter((c) => c.kind === 'dm')
  return (
    <aside className="overflow-y-auto border-r border-[var(--line)] bg-[rgba(12,17,27,.7)] px-2.5 py-3.5">
      <Section title="Channels" onAdd={onNewChannel} addLabel="Create a channel" />
      {rooms.map((c) => (
        <Item key={c.name} c={c} active={active === c.name} onSelect={onSelect}>
          <span className="w-3 text-center text-[var(--faint)]">#</span>
          {c.name}
        </Item>
      ))}
      <Section title="Direct messages" onAdd={onNewDm} addLabel="Start a DM" />
      {dms.length === 0 && <p className="px-2 text-xs text-[var(--faint)]">No DMs yet</p>}
      {dms.map((c) => {
        const other = dmLabel(c, me)
        return (
          <Item key={c.name} c={c} active={active === c.name} onSelect={onSelect}>
            <Avatar name={other} className="size-[18px] rounded-[5px] text-[9px]" />
            {other}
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
  children,
}: {
  c: Channel
  active: boolean
  onSelect: (n: string) => void
  children: React.ReactNode
}) {
  const unread = !active && (c.unread ?? 0) > 0
  return (
    <button
      onClick={() => onSelect(c.name)}
      className={cn(
        'mb-px flex w-full items-center gap-2 rounded-md px-2 py-[5px] text-left text-[13px] text-[var(--dim)] hover:bg-white/[.03]',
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
  )
}
