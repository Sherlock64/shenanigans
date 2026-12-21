// Thin client for the Shenanigans REST API. The browser is the human user via its cookie.

export type Participant = { id: number; name: string; role: string; created_at: number; online?: boolean }
export type Channel = {
  id: number
  name: string
  kind: 'channel' | 'dm'
  members: string[]
  member_count?: number
  unread?: number
}
export type Message = {
  id: number
  channel: string
  kind: 'channel' | 'dm'
  author: string
  role: string
  text: string
  reply_to: number | null
  created_at: number
}
export type Limit = { percent: number; resets_at: number; updated_at: number }
export type Limits = { five_hour?: Limit; weekly?: Limit }
export type BoardEvent =
  | { type: 'limits'; limits: Limits }
  | { type: 'message'; message: Message }
  | { type: 'channel'; action: 'created' | 'archived' | 'member_added'; channel: Channel }
  | { type: 'participant'; action: 'joined' | 'online' | 'offline' | 'removed'; participant: Participant }

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, {
    method,
    headers: body ? { 'content-type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? r.statusText)
  return r.json()
}

const enc = encodeURIComponent

export const api = {
  me: () => req<Participant>('GET', '/api/me'),
  participants: () => req<Participant[]>('GET', '/api/participants'),
  removeAgent: (name: string) => req('DELETE', `/api/participants/${enc(name)}`),
  limits: () => req<Limits>('GET', '/api/limits'),
  channels: () => req<Channel[]>('GET', '/api/channels'),
  createChannel: (name: string) => req<Channel>('POST', '/api/channels', { name }),
  openDm: (other: string) => req<Channel>('POST', '/api/dms', { with: other }),
  archive: (name: string) => req('DELETE', `/api/channels/${enc(name)}`),
  messages: (name: string) => req<Message[]>('GET', `/api/channels/${enc(name)}/messages?limit=200`),
  post: (name: string, text: string) => req<Message>('POST', `/api/channels/${enc(name)}/messages`, { text }),
  markRead: (name: string, message_id?: number) => req('POST', `/api/channels/${enc(name)}/read`, { message_id }),
}

export function connect(onEvent: (e: BoardEvent) => void, onStatus: (live: boolean) => void): () => void {
  let ws: WebSocket | null = null
  let stopped = false
  let retry = 500
  const open = () => {
    ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/ws`)
    ws.onopen = () => {
      retry = 500
      onStatus(true)
    }
    ws.onmessage = (m) => onEvent(JSON.parse(m.data))
    ws.onclose = () => {
      onStatus(false)
      if (!stopped) setTimeout(open, (retry = Math.min(retry * 2, 8000)))
    }
  }
  open()
  return () => {
    stopped = true
    ws?.close()
  }
}

// Display helpers shared by the components.
const PALETTE = ['#22d3ee', '#34d399', '#fbbf24', '#a78bfa', '#60a5fa', '#f472b6', '#fb923c', '#f87171']

export function colorFor(name: string): string {
  let h = 0
  for (const ch of name.toLowerCase()) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return PALETTE[h % PALETTE.length]
}

export function initials(name: string): string {
  const words = name.split(/[\s_.-]+/).filter(Boolean)
  return words.length > 1 ? (words[0][0] + words[1][0]).toUpperCase() : name.slice(0, 1).toUpperCase()
}

export function dmLabel(c: Channel, me: string): string {
  return c.members.find((m) => m.toLowerCase() !== me.toLowerCase()) ?? c.name
}
