import { cn } from '@/lib/utils'
import { colorFor, initials } from '@/api'

export function Avatar({ name, human, className }: { name: string; human?: boolean; className?: string }) {
  return (
    <div
      aria-hidden
      className={cn('grid flex-none place-items-center rounded-[7px] font-bold text-[#0b0f17]', className)}
      style={{ background: human ? 'linear-gradient(135deg,#f59e0b,#ef4444)' : colorFor(name) }}
    >
      {initials(name)}
    </div>
  )
}
