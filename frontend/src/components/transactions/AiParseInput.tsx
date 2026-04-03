/**
 * AI-powered one-sentence transaction input.
 * Styled like ChatInput: rounded pill, shadow, ArrowUp send.
 * Parses natural language and either saves directly or pre-fills the form.
 */

import { useState } from 'react'
import { ArrowUp } from 'lucide-react'
import { useParseTransaction, useCreateTransaction } from './api'
import { cn } from '../../lib/utils'
import type { TransactionParseResponse } from './types'

const TX_TYPE_LABEL: Record<TransactionParseResponse['type'], string> = {
  expense: '支出',
  income: '收入',
  transfer: '转账',
}

function canSaveParsedDirectly(parsed: TransactionParseResponse): boolean {
  if (!parsed.source_account_id) return false
  if (parsed.type === 'transfer') return Boolean(parsed.destination_account_id)
  return true
}

interface AiParseInputProps {
  selectedTag?: string
  onParsed?: (parsed: TransactionParseResponse) => void
  onSaveSuccess?: () => void
  darkMode?: boolean
  className?: string
}

export function AiParseInput({
  selectedTag = 'all',
  onParsed,
  onSaveSuccess,
  darkMode = false,
  className,
}: AiParseInputProps) {
  const [text, setText] = useState('')
  const [lastParsed, setLastParsed] = useState<TransactionParseResponse | null>(null)

  const parseMutation = useParseTransaction()
  const createMutation = useCreateTransaction()

  const handleSubmit = async (e?: React.FormEvent) => {
    e?.preventDefault()
    const trimmed = text.trim()
    if (!trimmed) return

    try {
      const parsed = await parseMutation.mutateAsync({
        text: trimmed,
      })
      setLastParsed(parsed)
      setText('')

      if (canSaveParsedDirectly(parsed)) return
      onParsed?.(parsed)
      setLastParsed(null)
    } catch {
      /* error shown via mutation */
    }
  }

  const handleSaveDirect = async () => {
    if (!lastParsed || !canSaveParsedDirectly(lastParsed)) return
    try {
      const result = await createMutation.mutateAsync({
        type: lastParsed.type,
        amount: lastParsed.amount,
        description: lastParsed.description,
        date: lastParsed.date,
        source_account_id: lastParsed.source_account_id!,
        ...(lastParsed.type === 'transfer' && lastParsed.destination_account_id
          ? { destination_account_id: lastParsed.destination_account_id }
          : {}),
        category_id: lastParsed.category_id ?? undefined,
        tags: selectedTag !== 'all' ? [selectedTag] : [],
      })
      if (result.success) {
        setLastParsed(null)
        onSaveSuccess?.()
      }
    } catch {
      /* error shown via mutation */
    }
  }

  const handleEdit = () => {
    if (lastParsed) {
      onParsed?.(lastParsed)
      setLastParsed(null)
    }
  }

  const dismissParsed = () => setLastParsed(null)

  const isPending = parseMutation.isPending || createMutation.isPending
  const hasError = parseMutation.isError || createMutation.isError
  const errorMsg = parseMutation.error?.message || createMutation.error?.message

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (text.trim() && !isPending) handleSubmit()
    }
  }

  return (
    <div className={cn('relative w-full', className)}>
      {/* Parsed result card — absolute overlay above input, does not occupy vertical space */}
      {lastParsed && (
        <div
          className={cn(
            'absolute bottom-full left-0 right-0 mb-2',
            'flex flex-wrap items-center gap-3 px-4 py-3 rounded-xl',
            'shadow-[0_2px_8px_rgba(0,0,0,0.05),0_0_1px_rgba(0,0,0,0.1)]',
            darkMode
              ? 'bg-zinc-800/80 text-zinc-100'
              : 'bg-white'
          )}
        >
          <span className={cn(
            'font-sans text-[13px] font-normal tracking-[-0.01em]',
            darkMode ? 'text-zinc-300' : 'text-zinc-600'
          )}>
            {lastParsed.description} · HK$ {lastParsed.amount.toFixed(2)}
            {' · '}
            {TX_TYPE_LABEL[lastParsed.type]}
            {(lastParsed.category_path || lastParsed.category_name) &&
              ` · ${lastParsed.category_path || lastParsed.category_name}`}
          </span>
          <div className="flex gap-2 ml-auto">
            <button
              type="button"
              onClick={handleEdit}
              disabled={isPending}
              className={cn(
                'text-[11px] font-medium transition-colors',
                darkMode ? 'text-zinc-400 hover:text-zinc-100' : 'text-zinc-500 hover:text-zinc-900'
              )}
            >
              编辑
            </button>
            <button
              type="button"
              onClick={handleSaveDirect}
              disabled={isPending || !canSaveParsedDirectly(lastParsed)}
              className={cn(
                'px-4 py-2 rounded-full text-[11px] font-medium transition-colors',
                darkMode
                  ? 'bg-white text-zinc-900 hover:bg-zinc-100'
                  : 'bg-zinc-900 text-white hover:bg-black'
              )}
            >
              {createMutation.isPending ? '保存中' : '保存'}
            </button>
            <button
              type="button"
              onClick={dismissParsed}
              disabled={isPending}
              className={cn(
                'text-[11px] font-medium transition-colors',
                darkMode ? 'text-zinc-500 hover:text-zinc-300' : 'text-zinc-400 hover:text-zinc-600'
              )}
              aria-label="Dismiss"
            >
              ✕
            </button>
          </div>
        </div>
      )}

      {/* Main input — ChatInput style */}
      <div className="w-full">
        <div
          className={cn(
            'relative flex flex-col p-2 pl-5 rounded-[22px]',
            'shadow-[0_2px_8px_rgba(0,0,0,0.05),0_0_1px_rgba(0,0,0,0.1)]',
            'transition-shadow duration-150',
            isPending
              ? 'bg-zinc-50/50'
              : 'focus-within:shadow-[0_4px_12px_rgba(0,0,0,0.08),0_0_1px_rgba(0,0,0,0.1)]',
            darkMode ? 'bg-zinc-800/60' : 'bg-white'
          )}
        >
          <input
            type="text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Add a transaction..."
            disabled={isPending}
            className={cn(
              'w-full bg-transparent py-2.5 pr-2 resize-none outline-none',
              'text-[16px] font-sans font-normal tracking-[-0.01em]',
              darkMode
                ? 'text-zinc-100 placeholder:text-zinc-500'
                : 'text-zinc-900 placeholder:text-zinc-400',
              'disabled:opacity-50 disabled:cursor-not-allowed'
            )}
          />
          <div className="flex items-center justify-end pb-1.5 pr-1">
            <button
              type="button"
              onClick={() => handleSubmit()}
              disabled={!text.trim() || isPending}
              className={cn(
                'flex items-center justify-center w-8 h-8 rounded-full transition-colors duration-150',
                text.trim() && !isPending
                  ? darkMode
                    ? 'bg-white text-zinc-900 hover:bg-zinc-100'
                    : 'bg-zinc-900 text-white hover:bg-zinc-700'
                  : 'bg-zinc-200 text-zinc-400 cursor-not-allowed'
              )}
              aria-label="AI 记账"
            >
              <ArrowUp size={18} strokeWidth={2} />
            </button>
          </div>
        </div>
      </div>

      {hasError && (
        <p className="mt-2 text-red-500 text-[11px] font-mono">{errorMsg}</p>
      )}
    </div>
  )
}
