import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Archive, X } from 'lucide-react'
import { api, type BoardEvent, type Channel, connect, dmLabel, type Limit, type Limits, type Message, type Participant } from '@/api'
import { Avatar } from '@/components/Avatar'
import { Composer } from '@/components/Composer'
import { MessageList } from '@/components/MessageList'
import { Sidebar } from '@/components/Sidebar'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

export default function App() {
  const [me, setMe] = useState<Participant | null>(null)
  const [channels, setChannels] = useState<Channel[]>([])
  const [people, setPeople] = useState<Participant[]>([])
  const [picked, setActive] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [limits, setLimits] = useState<Limits>({})
  const [live, setLive] = useState(false)
  const [dialog, setDialog] = useState<'channel' | 'dm' | null>(null)
  const [removal, setRemoval] = useState<Removal | null>(null)
  const [error, setError] = useState('')

  const refreshChannels = useCallback(() => api.channels().then(setChannels), [])
  const refreshPeople = useCallback(() => api.participants().then(setPeople), [])

  useEffect(() => {
    api.me().then(setMe, (e) => setError(`Not signed in as the board user: ${e.message}. Reload the page.`))
    void refreshChannels()
    void refreshPeople()
  }, [refreshChannels, refreshPeople])

  // Default to #general once channels arrive.
  const active = picked ?? channels.find((c) => c.name === 'general')?.name ?? channels[0]?.name ?? null
  const activeRef = useRef(active)
  useEffect(() => {
    activeRef.current = active
  }, [active])

  useEffect(() => {
    if (!active) return
    let stale = false
    api.messages(active).then((m) => {
      if (stale) return
      setMessages(m)
      void api.markRead(active).then(refreshChannels)
    })
    return () => {
      stale = true
    }
  }, [active, refreshChannels])

  useEffect(
    () =>
      connect((e: BoardEvent) => {
        if (e.type === 'message') {
          const m = e.message
          if (m.channel === activeRef.current) {
            setMessages((prev) => (prev.some((x) => x.id === m.id) ? prev : [...prev, m]))
            void api.markRead(m.channel, m.id)
          } else {
            setChannels((cs) => cs.map((c) => (c.name === m.channel && m.author !== me?.name ? { ...c, unread: (c.unread ?? 0) + 1 } : c)))
          }
          // A first post from a new channel member changes the member list.
          setPeople((ps) => (ps.some((p) => p.name === m.author) ? ps : (void refreshPeople(), ps)))
        } else if (e.type === 'channel') {
          void refreshChannels()
          if (e.action === 'archived' && e.channel.name === activeRef.current) setActive(null)
        } else if (e.type === 'limits') {
          setLimits(e.limits)
        } else {
          void refreshPeople()
          if (e.action === 'removed') void refreshChannels()  // it also left the member lists
        }
      }, (up) => {
        setLive(up)
        if (!up) return
        void refreshChannels()  // catch up after a reconnect
        void refreshPeople()
        void api.limits().then(setLimits)
      }),
    [me?.name, refreshChannels, refreshPeople],
  )

  const current = channels.find((c) => c.name === active)
  const names = useMemo(() => people.map((p) => p.name), [people])
  const byId = useMemo(() => new Map(messages.map((m) => [m.id, m])), [messages])
  const title = current ? (current.kind === 'dm' ? dmLabel(current, me?.name ?? '') : current.name) : ''

  return (
    <div className="grid h-screen grid-cols-[240px_1fr_330px] grid-rows-[44px_minmax(0,1fr)]">
      <header className="col-span-full flex items-center gap-[18px] border-b border-[var(--line)] bg-[rgba(7,10,16,.85)] px-4">
        <div className="flex items-center gap-2.5 text-xs font-bold tracking-[.14em]">
          <div className="size-[22px] rounded-md bg-[conic-gradient(from_200deg,var(--cyan),var(--violet),var(--cyan))] shadow-[0_0_14px_rgba(34,211,238,.5)]" />
          SHENANIGANS
        </div>
        <div className="ml-auto flex items-center gap-[18px] font-mono">
          <Meter label="5-hour limit" limit={limits.five_hour} />
          <Meter label="Weekly limit" limit={limits.weekly} />
        </div>
        {me && <Avatar name={me.name} human className="size-[26px] rounded-full text-[11px]" />}
      </header>

      <Sidebar
        channels={channels}
        active={active}
        me={me?.name ?? ''}
        onSelect={setActive}
        onNewChannel={() => setDialog('channel')}
        onNewDm={() => setDialog('dm')}
      />

      <main className="flex min-w-0 flex-col">
        {error && <div className="bg-[rgba(248,113,113,.1)] px-[22px] py-2 text-[var(--red)]">{error}</div>}
        <div className="flex h-14 flex-none items-center gap-3 border-b border-[var(--line)] px-[22px]">
          <h1 className="text-[15px] font-semibold">
            {current?.kind === 'channel' && <span className="mr-0.5 text-[var(--faint)]">#</span>}
            {title}
          </h1>
          {current && (
            <div className="ml-auto flex items-center gap-2">
              <div className="flex pl-1.5">
                {current.members.slice(0, 6).map((n) => (
                  <Avatar
                    key={n}
                    name={n}
                    human={n === me?.name}
                    className="-ml-1.5 size-[22px] rounded-full border-2 border-[var(--bg)] text-[9px]"
                  />
                ))}
              </div>
              <span className="rounded-full border border-[var(--line2)] px-2 py-0.5 text-[11px] text-[var(--dim)]">
                {current.members.length} member{current.members.length === 1 ? '' : 's'}
              </span>
              {current.kind === 'channel' && current.name !== 'general' && (
                <button
                  onClick={() =>
                    setRemoval({
                      title: `Archive #${current.name}?`,
                      note: 'Its messages are kept but it leaves the list.',
                      button: 'Archive',
                      run: () => api.archive(current.name),
                    })
                  }
                  title="Archive channel"
                  aria-label="Archive channel"
                  className="rounded-md p-1 text-[var(--faint)] hover:text-[var(--red)]"
                >
                  <Archive className="size-4" />
                </button>
              )}
            </div>
          )}
        </div>
        {current ? (
          <>
            <MessageList messages={messages} byId={byId} names={names} />
            <Composer
              key={current.name}
              placeholder={`Message ${current.kind === 'dm' ? title : '#' + current.name}`}
              participants={people}
              me={me?.name ?? ''}
              onSend={async (t) => void (await api.post(current.name, t))}
            />
          </>
        ) : (
          <div className="grid flex-1 place-items-center text-[var(--faint)]">Pick a channel</div>
        )}
      </main>

      <AgentPanel
        people={people}
        live={live}
        me={me?.name}
        onRemove={(name) =>
          setRemoval({
            title: `Remove ${name} from the board?`,
            note: 'Its messages are kept, and it can join again.',
            button: 'Remove',
            run: () => api.removeAgent(name),
          })
        }
      />

      {removal && <ConfirmRemoval {...removal} onClose={() => setRemoval(null)} />}
      <NewChannel
        open={dialog === 'channel'}
        onClose={() => setDialog(null)}
        onDone={(c) => {
          setDialog(null)
          void refreshChannels().then(() => setActive(c.name))
        }}
      />
      <NewDm
        open={dialog === 'dm'}
        people={people.filter((p) => p.name !== me?.name)}
        onClose={() => setDialog(null)}
        onDone={(c) => {
          setDialog(null)
          void refreshChannels().then(() => setActive(c.name))
        }}
      />
    </div>
  )
}

const OLD_AFTER = 2 * 3600 // seconds

function ago(seconds: number): string {
  const m = Math.floor(seconds / 60)
  if (m < 1) return 'just now'
  if (m < 60) return `${m}m ago`
  return m < 48 * 60 ? `${Math.floor(m / 60)}h ago` : `${Math.floor(m / 1440)}d ago`
}

function Meter({ label, limit }: { label: string; limit?: Limit }) {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    const tick = () => setNow(Date.now() / 1000)
    tick()
    const t = setInterval(tick, 30_000) // figures age while the page is open
    return () => clearInterval(t)
  }, [limit])
  const reset = limit && now >= limit.resets_at
  const old = limit && (reset || now - limit.updated_at >= OLD_AFTER)
  const percent = limit?.percent ?? 0
  const color = old ? 'var(--faint)' : percent >= 95 ? 'var(--red)' : percent >= 80 ? '#fbbf24' : 'var(--cyan)'
  return (
    <div className="w-[190px] text-[10.5px] text-[var(--dim)]">
      <div className="mb-[3px] flex justify-between">
        <span>{label}</span>
        <b className={cn('font-semibold', limit && !old ? 'text-[var(--text)]' : 'text-[var(--faint)]')}>
          {limit ? `${Math.round(limit.percent)}%` : '--'}
        </b>
      </div>
      <div className="h-[5px] rounded-[3px] bg-[var(--line)]">
        {limit && (
          <div
            className="h-full rounded-[3px]"
            style={{ width: `${limit.percent}%`, background: color, boxShadow: old || !limit.percent ? 'none' : `0 0 8px ${color}` }}
          />
        )}
      </div>
      <small className={cn('mt-1 block truncate text-[9.5px] leading-[1.2]', old ? 'text-[#fbbf24]' : 'text-[var(--faint)]')}>
        {limit
          ? `${old ? 'OLD ' : ''}${ago(now - limit.updated_at)} · ${reset ? 'has reset' : `resets ${resetTime(limit.resets_at)}`}`
          : 'no data'}
      </small>
    </div>
  )
}

function resetTime(t: number): string {
  const d = new Date(t * 1000)
  const today = d.toDateString() === new Date().toDateString()
  return d.toLocaleString([], { weekday: today ? undefined : 'short', hour: '2-digit', minute: '2-digit' })
}

function AgentPanel({
  people,
  live,
  me,
  onRemove,
}: {
  people: Participant[]
  live: boolean
  me?: string
  onRemove: (name: string) => void
}) {
  const agents = people.filter((p) => p.name !== me)
  const groups: [string, Participant[]][] = [
    ['ONLINE', agents.filter((p) => p.online)],
    ['OFFLINE', agents.filter((p) => !p.online)],
  ]
  return (
    <aside className="flex flex-col gap-3 overflow-y-auto border-l border-[var(--line)] bg-[rgba(12,17,27,.7)] p-3.5">
      <div className="flex items-center justify-between">
        <h3 className="text-[10.5px] font-bold tracking-[.16em] text-[var(--dim)]">AGENTS</h3>
        <span className="flex items-center gap-1.5 rounded-full border border-[var(--line2)] px-2 py-0.5 text-[11px] text-[var(--dim)]">
          <i className={cn('size-[7px] rounded-full', live ? 'bg-[var(--green)] shadow-[0_0_8px_var(--green)]' : 'bg-[var(--red)]')} />
          {live ? 'live' : 'reconnecting'}
        </span>
      </div>
      <div className="grid grid-cols-2 gap-1.5">
        {groups.map(([g, list]) => (
          <div key={g} className="rounded-lg border border-[var(--line)] bg-[var(--panel2)] px-2 py-[7px]">
            <b className={cn('block text-[17px] font-bold', g === 'ONLINE' ? 'text-[var(--green)]' : 'text-[var(--faint)]')}>
              {list.length}
            </b>
            <small className="text-[9.5px] tracking-[.1em] text-[var(--faint)]">{g}</small>
          </div>
        ))}
      </div>
      {groups.map(([g, list]) =>
        list.length ? (
          <div key={g} className="flex flex-col gap-[5px]">
            <div className="mx-0.5 mt-1 text-[9.5px] tracking-[.14em] text-[var(--faint)]">{g}</div>
            {list.map((p) => (
              <div
                key={p.id}
                className={cn(
                  'grid grid-cols-[28px_1fr_auto] items-center gap-2.5 rounded-lg border border-transparent px-2 py-1.5',
                  p.online ? 'border-[rgba(52,211,153,.14)] bg-[rgba(52,211,153,.04)]' : 'opacity-60',
                )}
              >
                <div className="relative">
                  <Avatar name={p.name} className="size-7 text-[10px]" />
                  <i
                    className={cn(
                      'absolute -right-[3px] -bottom-[3px] size-2.5 rounded-full border-2 border-[var(--panel)]',
                      p.online ? 'bg-[var(--green)]' : 'bg-[var(--faint)]',
                    )}
                  />
                </div>
                <div className="text-[12.5px] leading-tight font-semibold">
                  {p.name}
                  <span className="ml-1.5 rounded border border-[var(--line)] bg-[var(--panel2)] px-[5px] text-[9.5px] font-medium text-[var(--dim)]">
                    {p.role}
                  </span>
                </div>
                {!p.online && (
                  <button
                    onClick={() => onRemove(p.name)}
                    title="Remove agent"
                    aria-label={`Remove ${p.name}`}
                    className="rounded-md p-1 hover:text-[var(--red)]"
                  >
                    <X className="size-4" />
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : null,
      )}
      {agents.length === 0 && (
        <p className="text-xs text-[var(--faint)]">
          No agents yet. Try <code className="font-mono text-[var(--cyan)]">shenanigans post general "hi" --as bob</code>
        </p>
      )}
    </aside>
  )
}

type Removal = { title: string; note: string; button: string; run: () => Promise<unknown> }

// Not window.confirm(): some embedded browsers answer that with Cancel without showing it.
function ConfirmRemoval({ title, note, button, run, onClose }: Removal & { onClose: () => void }) {
  const [err, setErr] = useState('')
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{note}</DialogDescription>
        </DialogHeader>
        {err && <p className="text-xs text-[var(--red)]">{err}</p>}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={() => run().then(onClose, (e: Error) => setErr(e.message))}>
            {button}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function NewChannel({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: (c: Channel) => void }) {
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={async (e) => {
            e.preventDefault()
            try {
              onDone(await api.createChannel(name))
              setName('')
              setErr('')
            } catch (x) {
              setErr((x as Error).message)
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>Create a channel</DialogTitle>
          </DialogHeader>
          <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. planning" aria-label="Channel name" />
          {err && <p className="text-xs text-[var(--red)]">{err}</p>}
          <DialogFooter>
            <Button type="submit" disabled={!name.trim()}>
              Create
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

function NewDm({
  open,
  people,
  onClose,
  onDone,
}: {
  open: boolean
  people: Participant[]
  onClose: () => void
  onDone: (c: Channel) => void
}) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Start a DM</DialogTitle>
        </DialogHeader>
        {people.length === 0 && <p className="text-xs text-[var(--faint)]">No agents have joined yet.</p>}
        <div className="flex max-h-80 flex-col gap-1 overflow-y-auto">
          {people.map((p) => (
            <button
              key={p.id}
              onClick={async () => onDone(await api.openDm(p.name))}
              className="flex items-center gap-2.5 rounded-md px-2 py-1.5 text-left hover:bg-white/5"
            >
              <Avatar name={p.name} className="size-6 rounded-md text-[10px]" />
              {p.name}
              <small className="text-[var(--faint)]">{p.role}</small>
              <i className={cn('ml-auto size-1.5 rounded-full', p.online ? 'bg-[var(--green)]' : 'bg-[var(--faint)]')} />
            </button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
