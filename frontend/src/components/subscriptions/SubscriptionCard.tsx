import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import type { SubscriptionResponse } from '@/shared/api/generated/model'
import { motion } from 'framer-motion'
import { CalendarClock, Pencil, RefreshCw, Trash2 } from 'lucide-react'
import { useState } from 'react'

const FREQUENCY_LABEL: Record<string, string> = {
  weekly: 'Weekly',
  monthly: 'Monthly',
  yearly: 'Yearly',
}

interface SubscriptionCardProps {
  subscription: SubscriptionResponse
  index?: number
  onEdit: (sub: SubscriptionResponse) => void
  onDelete: (sub: SubscriptionResponse) => void
}

export function SubscriptionCard({
  subscription: sub,
  index = 0,
  onEdit,
  onDelete,
}: SubscriptionCardProps) {
  const [isHovered, setIsHovered] = useState(false)

  const currencySymbol = sub.currency === 'HKD' ? 'HK$' : sub.currency
  const daysUntilBilling = Math.ceil(
    (new Date(sub.next_billing_date).getTime() - Date.now()) / (1000 * 60 * 60 * 24)
  )
  const isOverdue = daysUntilBilling < 0
  const isDueSoon = daysUntilBilling >= 0 && daysUntilBilling <= 3

  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.07 }}
      className={cn(
        'group relative bg-white border border-zinc-100 rounded-xl overflow-hidden transition-all duration-500',
        'hover:shadow-[0_20px_40px_-15px_rgba(0,0,0,0.06)]',
        !sub.active && 'opacity-50'
      )}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Active indicator stripe */}
      <div
        className={cn(
          'absolute top-0 left-0 w-1 h-full transition-colors duration-300',
          sub.active ? 'bg-zinc-900' : 'bg-zinc-200'
        )}
      />

      <div className="pl-6 pr-6 pt-6 pb-5">
        {/* Header */}
        <div className="flex items-start justify-between mb-4">
          <div className="flex-1 min-w-0">
            <h3 className="text-base font-light tracking-tight text-zinc-900 leading-tight truncate">
              {sub.name}
            </h3>
            <div className="mt-1.5 flex items-center gap-1.5">
              <Badge
                variant="outline"
                className="text-[10px] uppercase tracking-[0.15em] text-zinc-400 border-zinc-200 bg-transparent px-1.5 py-0 font-mono rounded"
              >
                {FREQUENCY_LABEL[sub.frequency] ?? sub.frequency}
              </Badge>
              {sub.auto_post && (
                <Badge
                  variant="outline"
                  className="text-[9px] uppercase tracking-[0.15em] text-zinc-400 border-zinc-200 bg-zinc-50 px-1.5 py-0 font-mono rounded gap-1"
                >
                  <RefreshCw className="w-2.5 h-2.5" />
                  Auto
                </Badge>
              )}
            </div>
          </div>

          {/* Amount */}
          <div className="text-right shrink-0 ml-4">
            <div className="flex items-baseline gap-0.5">
              <span className="text-[10px] font-mono text-zinc-400">{currencySymbol}</span>
              <span className="text-2xl font-light tracking-tighter text-zinc-900 tabular-nums">
                {sub.amount.toLocaleString()}
              </span>
            </div>
          </div>
        </div>

        {/* Next billing date */}
        <div
          className={cn(
            'flex items-center gap-1.5 text-[10px] font-mono tracking-wide',
            isOverdue ? 'text-red-500' : isDueSoon ? 'text-amber-500' : 'text-zinc-400'
          )}
        >
          <CalendarClock className="w-3 h-3" />
          <span>
            {isOverdue
              ? `Overdue by ${Math.abs(daysUntilBilling)}d`
              : daysUntilBilling === 0
                ? 'Due today'
                : `Due in ${daysUntilBilling}d — ${sub.next_billing_date}`}
          </span>
        </div>
      </div>

      {/* Hover actions */}
      <motion.div
        initial={{ height: 0, opacity: 0 }}
        animate={{
          height: isHovered ? 'auto' : 0,
          opacity: isHovered ? 1 : 0,
        }}
        transition={{ duration: 0.25, ease: 'easeInOut' }}
        className="bg-zinc-50 border-t border-zinc-100 overflow-hidden"
      >
        <div className="px-6 py-3 flex gap-2">
          <button
            type="button"
            onClick={() => onEdit(sub)}
            className="flex-1 flex items-center justify-center gap-2 py-2.5 border border-zinc-200 bg-white hover:border-zinc-900 transition-all rounded-md group/btn"
          >
            <Pencil className="w-3.5 h-3.5 text-zinc-400 group-hover/btn:text-zinc-900" />
            <span className="text-[10px] uppercase tracking-[0.2em] font-medium text-zinc-400 group-hover/btn:text-zinc-900">
              Edit
            </span>
          </button>
          <button
            type="button"
            onClick={() => onDelete(sub)}
            className="flex-1 flex items-center justify-center gap-2 py-2.5 border border-zinc-200 bg-white hover:border-red-200 hover:bg-red-50 transition-all rounded-md group/btn"
          >
            <Trash2 className="w-3.5 h-3.5 text-zinc-400 group-hover/btn:text-red-600" />
            <span className="text-[10px] uppercase tracking-[0.2em] font-medium text-zinc-400 group-hover/btn:text-red-600">
              Delete
            </span>
          </button>
        </div>
      </motion.div>
    </motion.div>
  )
}
