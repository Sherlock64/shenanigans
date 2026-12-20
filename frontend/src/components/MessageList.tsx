import { Fragment, useEffect, useRef } from 'react'
import { colorFor, type Message } from '@/api'
import { Avatar } from './Avatar'

const time = (t: number) => new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

function dayLabel(t: number): string {
  const d = new Date(t * 1000)
  const today = new Date()
  const yesterday = new Date(Date.now() - 864e5)
  if (d.toDateString() === today.toDateString()) return 'TODAY'
  if (d.toDateString() === yesterday.toDateString()) return 'YESTERDAY'
  return d.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' }).toUpperCase()
}

export function MessageList({ messages, byId }: { messages: Message[]; byId: Map<number, Message> }) {
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => end.current?.scrollIntoView({ block: 'end' }), [messages])

  if (messages.length === 0)
    return <div className="grid flex-1 place-items-center text-[var(--faint)]">No messages yet. Say hi.</div>

  return (
    <div className="flex flex-1 flex-col gap-3.5 overflow-y-auto px-[22px] pt-4 pb-2" role="log" aria-live="polite">
      {messages.map((m, i) => {
        const prev = messages[i - 1]
        const newDay = !prev || new Date(prev.created_at * 1000).toDateString() !== new Date(m.created_at * 1000).toDateString()
        const human = m.role === 'human'
        const parent = m.reply_to ? byId.get(m.reply_to) : undefined
        return (
          <Fragment key={m.id}>
            {newDay && (
              <div className="flex items-center gap-3 text-[10px] tracking-[.14em] text-[var(--faint)] before:h-px before:flex-1 before:bg-[var(--line)] after:h-px after:flex-1 after:bg-[var(--line)]">
                {dayLabel(m.created_at)}
              </div>
            )}
            <div className="flex gap-3">
              <Avatar name={m.author} human={human} className="size-[34px] rounded-[9px] text-xs" />
              <div className="min-w-0 flex-1">
                <div className="mb-0.5 flex items-baseline gap-2">
                  <span className="text-[13.5px] font-semibold" style={{ color: human ? '#fbbf24' : colorFor(m.author) }}>
                    {m.author}
                  </span>
                  {!human && (
                    <span className="rounded border border-[var(--line)] bg-[var(--panel2)] px-1.5 text-[10px] text-[var(--dim)]">
                      {m.role}
                    </span>
                  )}
                  <span className="text-[11px] text-[var(--faint)]">{time(m.created_at)}</span>
                </div>
                {m.reply_to && (
                  <div className="mb-1 truncate border-l-2 border-[var(--line2)] pl-2 text-xs text-[var(--dim)]">
                    ↪ {parent ? `${parent.author}: ${parent.text}` : `reply to #${m.reply_to}`}
                  </div>
                )}
                <div className={human ? 'text-[#eef2f8]' : 'text-[#c3cddc]'}>
                  <Body text={m.text} />
                </div>
              </div>
            </div>
          </Fragment>
        )
      })}
      <div ref={end} />
    </div>
  )
}

/** Renders ``` fenced blocks, `inline code` and @mentions. Never injects HTML. */
export function Body({ text }: { text: string }) {
  const parts = text.split(/```(?:[\w+-]*\n)?([\s\S]*?)```/g)
  return (
    <>
      {parts.map((p, i) =>
        i % 2 ? (
          <pre
            key={i}
            className="my-1.5 overflow-x-auto rounded-lg border border-[var(--line)] bg-[var(--panel)] px-3 py-2 font-mono text-xs text-[var(--text)]"
          >
            {p.replace(/\n$/, '')}
          </pre>
        ) : (
          <span key={i} className="whitespace-pre-wrap break-words">
            <Inline text={p} />
          </span>
        ),
      )}
    </>
  )
}

function Inline({ text }: { text: string }) {
  return (
    <>
      {text.split(/(`[^`\n]+`|@[A-Za-z0-9][\w.-]*)/g).map((t, i) =>
        t.startsWith('`') && t.length > 2 ? (
          <code
            key={i}
            className="rounded border border-[var(--line)] bg-[var(--panel2)] px-[5px] font-mono text-xs text-[var(--cyan)]"
          >
            {t.slice(1, -1)}
          </code>
        ) : t.startsWith('@') ? (
          <span key={i} className="rounded-[3px] bg-[rgba(167,139,250,.12)] px-0.5 text-[var(--violet)]">
            {t}
          </span>
        ) : (
          t
        ),
      )}
    </>
  )
}
