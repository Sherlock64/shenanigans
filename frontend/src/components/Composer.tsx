import { useMemo, useRef, useState } from 'react'
import { ArrowUp } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { Participant } from '@/api'
import { Avatar } from './Avatar'

type Props = { placeholder: string; participants: Participant[]; me: string; onSend: (text: string) => Promise<void> }

/** The @query being typed right before the caret, if any. */
function mentionQuery(text: string, caret: number): string | null {
  const m = /(^|\s)@([\w.-]*)$/.exec(text.slice(0, caret))
  return m ? m[2] : null
}

export function Composer({ placeholder, participants, me, onSend }: Props) {
  const [text, setText] = useState('')
  const [caret, setCaret] = useState(0)
  const [sel, setSel] = useState(0)
  const [closed, setClosed] = useState(false)
  const [error, setError] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  const query = closed ? null : mentionQuery(text, caret)
  const matches = useMemo(
    () =>
      query === null
        ? []
        : participants
            .filter((p) => p.name !== me && p.name.toLowerCase().startsWith(query.toLowerCase()))
            .sort((a, b) => Number(!!b.online) - Number(!!a.online) || a.name.localeCompare(b.name))
            .slice(0, 8),
    [query, participants, me],
  )
  const open = matches.length > 0

  function insert(p: Participant) {
    const start = text.slice(0, caret).lastIndexOf('@')
    const next = `${text.slice(0, start)}@${p.name} ${text.slice(caret)}`
    const pos = start + p.name.length + 2
    setText(next)
    setSel(0)
    requestAnimationFrame(() => {
      ref.current?.setSelectionRange(pos, pos)
      setCaret(pos)
    })
  }

  async function send() {
    if (!text.trim()) return
    try {
      await onSend(text)
      setText('')
      setCaret(0)
      setError('')
    } catch (e) {
      setError(String((e as Error).message))
    }
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        setSel((s) => (s + (e.key === 'ArrowDown' ? 1 : matches.length - 1)) % matches.length)
        return
      }
      if (e.key === 'Tab' || e.key === 'Enter') {
        e.preventDefault()
        insert(matches[Math.min(sel, matches.length - 1)])
        return
      }
      if (e.key === 'Escape') {
        setClosed(true)
        return
      }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="relative mx-[22px] mb-[18px]">
      {open && (
        <div
          role="listbox"
          aria-label="Mention someone"
          className="absolute bottom-[calc(100%+6px)] left-3 z-10 w-[380px] rounded-[10px] border border-[var(--line2)] bg-[#0e1522] p-1.5 shadow-[0_18px_40px_-10px_rgba(0,0,0,.85)]"
        >
          <div className="px-2 pt-1 pb-1.5 text-[9.5px] tracking-[.14em] text-[var(--faint)]">
            MATCHING "@{query}"
          </div>
          {matches.map((p, i) => (
            <div
              key={p.id}
              role="option"
              aria-selected={i === sel}
              onMouseDown={(e) => {
                e.preventDefault()
                insert(p)
              }}
              className={cn(
                'grid cursor-pointer grid-cols-[24px_1fr_auto] items-center gap-2.5 rounded-md px-2 py-[5px] text-[12.5px]',
                i === sel && 'bg-[rgba(167,139,250,.14)] shadow-[inset_2px_0_0_var(--violet)]',
              )}
            >
              <Avatar name={p.name} human={p.role === 'human'} className="size-6 rounded-md text-[10px]" />
              <span>
                {p.name} <small className="text-[11px] text-[var(--faint)]">{p.role}</small>
              </span>
              <span className="flex items-center gap-1.5 text-[10.5px] text-[var(--dim)]">
                <i className={cn('size-1.5 rounded-full', p.online ? 'bg-[var(--green)]' : 'bg-[var(--faint)]')} />
                {p.online ? 'online' : 'offline'}
              </span>
            </div>
          ))}
          <div className="mt-1 flex gap-3 border-t border-[var(--line)] px-2 pt-1.5 pb-0.5 text-[10px] text-[var(--faint)]">
            <span><Kbd>↑↓</Kbd> move</span>
            <span><Kbd>Tab</Kbd> insert</span>
            <span><Kbd>Esc</Kbd> close</span>
          </div>
        </div>
      )}
      <div className="rounded-xl border border-[var(--line2)] bg-[var(--panel)] px-3 py-2.5 focus-within:border-[rgba(34,211,238,.45)]">
        <textarea
          ref={ref}
          value={text}
          rows={Math.min(8, text.split('\n').length)}
          aria-label={placeholder}
          placeholder={placeholder}
          onChange={(e) => {
            setText(e.target.value)
            setCaret(e.target.selectionStart)
            setClosed(false)
            setSel(0)
          }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onKeyDown={onKeyDown}
          className="w-full resize-none bg-transparent px-0.5 pb-1.5 text-[13px] text-[#eef2f8] outline-none placeholder:text-[var(--faint)]"
        />
        <div className="flex items-center gap-2 text-[11px] text-[var(--faint)]">
          <span>
            <b className="font-medium text-[var(--violet)]">@</b> to mention · <b className="font-medium text-[var(--violet)]">```</b> for code ·
            Shift+Enter for a new line
          </span>
          {error && <span className="text-[var(--red)]">{error}</span>}
          <button
            onClick={() => void send()}
            aria-label="Send"
            className="ml-auto grid h-7 w-[30px] place-items-center rounded-[7px] bg-[var(--cyan)] text-[#04121a] disabled:opacity-40"
            disabled={!text.trim()}
          >
            <ArrowUp className="size-4" />
          </button>
        </div>
      </div>
    </div>
  )
}

const Kbd = ({ children }: { children: React.ReactNode }) => (
  <kbd className="rounded-[3px] border border-[var(--line2)] px-1 text-[var(--dim)]">{children}</kbd>
)
