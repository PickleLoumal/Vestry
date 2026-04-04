/**
 * AI-powered one-sentence transaction input.
 * - default: pill + soft shadow (Transactions quick-add footer)
 * - sidebar: tight radius, border, flat — app shell quick entry
 */

import { ArrowUp } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/Button'

import { cn } from '../../lib/utils'
import { useCreateTransaction, useParseTransaction } from './api'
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
  /** Associate with a <label htmlFor={id}> for accessibility */
  inputId?: string
  /** Layout + chrome; sidebar uses smaller radius and border-first styling */
  variant?: 'default' | 'sidebar'
}

export function AiParseInput({
  selectedTag = 'all',
  onParsed,
  onSaveSuccess,
  darkMode = false,
  className,
  inputId,
  variant = 'default',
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
        const savedDescription = lastParsed.description
        setLastParsed(null)
        toast.success('记账成功', {
          description: savedDescription,
        })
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

  const dismissParsed = () => {
    if (!lastParsed) return
    setLastParsed(null)
    toast.info('已取消', {
      description: '未保存本条记账预览',
    })
  }

  const isPending = parseMutation.isPending || createMutation.isPending
  const hasError = parseMutation.isError || createMutation.isError
  const errorMsg = parseMutation.error?.message || createMutation.error?.message

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (text.trim() && !isPending) handleSubmit()
    }
  }

  const editLabel = variant === 'sidebar' ? 'Edit' : '编辑'
  const saveLabel = createMutation.isPending
    ? variant === 'sidebar'
      ? 'Saving…'
      : '保存中'
    : variant === 'sidebar'
      ? 'Save'
      : '保存'
  const dismissIsText = variant === 'sidebar'
  const placeholder = variant === 'sidebar' ? 'Describe a transaction…' : 'Add a transaction…'
  const sendAria = variant === 'sidebar' ? 'Parse with AI' : 'AI 记账'

  return (
    <div className={cn('relative w-full', className)}>
      {lastParsed && (
        <div
          className={cn(
            'absolute bottom-full left-0 right-0 mb-2',
            variant === 'sidebar'
              ? 'flex flex-col gap-2 rounded-md border border-zinc-200 bg-white px-3 py-2.5 shadow-none'
              : 'flex flex-wrap items-center gap-3 rounded-xl border border-transparent px-4 py-3 shadow-[0_2px_8px_rgba(0,0,0,0.05),0_0_1px_rgba(0,0,0,0.1)]',
            variant !== 'sidebar' && (darkMode ? 'bg-zinc-800/80 text-zinc-100' : 'bg-white'),
            variant === 'sidebar' && darkMode && 'border-zinc-700 bg-zinc-900 text-zinc-100'
          )}
        >
          <span
            className={cn(
              'min-w-0 font-normal leading-snug tracking-[-0.01em] text-pretty',
              variant === 'sidebar' ? 'text-[11px]' : 'flex-1 text-[13px]',
              darkMode ? 'text-zinc-300' : 'text-zinc-600'
            )}
          >
            {lastParsed.description} · HK$ {lastParsed.amount.toFixed(2)}
            {' · '}
            {TX_TYPE_LABEL[lastParsed.type]}
            {(lastParsed.category_path || lastParsed.category_name) &&
              ` · ${lastParsed.category_path || lastParsed.category_name}`}
          </span>
          <div
            className={cn(
              'flex flex-wrap items-center gap-2',
              variant !== 'sidebar' && 'ml-auto shrink-0'
            )}
          >
            <button
              type="button"
              onClick={handleEdit}
              disabled={isPending}
              className={cn(
                'text-[11px] font-medium transition-colors',
                darkMode ? 'text-zinc-400 hover:text-zinc-100' : 'text-zinc-500 hover:text-zinc-900'
              )}
            >
              {editLabel}
            </button>
            {variant === 'sidebar' ? (
              <Button
                type="button"
                size="xs"
                variant="default"
                className="h-7 rounded-md px-2.5"
                onClick={handleSaveDirect}
                disabled={isPending || !canSaveParsedDirectly(lastParsed)}
              >
                {saveLabel}
              </Button>
            ) : (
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
                {saveLabel}
              </button>
            )}
            <button
              type="button"
              onClick={dismissParsed}
              disabled={isPending}
              className={cn(
                'min-h-8 min-w-8 font-medium transition-colors',
                dismissIsText
                  ? 'text-[11px] text-zinc-500 hover:text-zinc-800'
                  : 'inline-flex items-center justify-center text-base leading-none text-zinc-400 hover:text-zinc-600',
                darkMode &&
                  (dismissIsText
                    ? 'text-zinc-500 hover:text-zinc-200'
                    : 'text-zinc-500 hover:text-zinc-300')
              )}
              aria-label="Dismiss preview"
            >
              {dismissIsText ? 'Close' : '×'}
            </button>
          </div>
        </div>
      )}

      <div className="w-full">
        {variant === 'sidebar' ? (
          <div
            className={cn(
              'flex min-h-10 items-center gap-1 rounded-md border bg-white px-3 py-1 transition-colors',
              'border-zinc-200 shadow-none',
              'focus-within:border-zinc-300 focus-within:ring-1 focus-within:ring-zinc-900/8',
              isPending && 'border-zinc-100 bg-zinc-50/80',
              darkMode && 'border-zinc-700 bg-zinc-900'
            )}
          >
            <input
              id={inputId}
              type="text"
              name="sidebar-ai-ledger"
              autoComplete="off"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder={placeholder}
              disabled={isPending}
              className={cn(
                'min-w-0 flex-1 border-0 bg-transparent py-2 text-sm outline-none',
                'font-sans font-normal tracking-[-0.01em] placeholder:text-zinc-400',
                darkMode ? 'text-zinc-100 placeholder:text-zinc-500' : 'text-zinc-900',
                'disabled:cursor-not-allowed disabled:opacity-50'
              )}
              aria-label={inputId ? undefined : placeholder}
            />
            <Button
              type="button"
              size="icon-xs"
              variant="default"
              disabled={!text.trim() || isPending}
              className="shrink-0 rounded-md"
              aria-label={sendAria}
              onClick={() => handleSubmit()}
            >
              <ArrowUp data-icon="inline-start" className="size-3" strokeWidth={2} aria-hidden />
            </Button>
          </div>
        ) : (
          <div
            className={cn(
              'relative flex flex-col rounded-[22px] p-2 pl-5',
              'shadow-[0_2px_8px_rgba(0,0,0,0.05),0_0_1px_rgba(0,0,0,0.1)]',
              'transition-shadow duration-150',
              isPending
                ? 'bg-zinc-50/50'
                : 'focus-within:shadow-[0_4px_12px_rgba(0,0,0,0.08),0_0_1px_rgba(0,0,0,0.1)]',
              darkMode ? 'bg-zinc-800/60' : 'bg-white'
            )}
          >
            <input
              id={inputId}
              type="text"
              name="quick-add-ai-ledger"
              autoComplete="off"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder={placeholder}
              disabled={isPending}
              className={cn(
                'w-full resize-none bg-transparent py-2.5 pr-2 outline-none',
                'font-sans text-[16px] font-normal tracking-[-0.01em]',
                darkMode
                  ? 'text-zinc-100 placeholder:text-zinc-500'
                  : 'text-zinc-900 placeholder:text-zinc-400',
                'disabled:cursor-not-allowed disabled:opacity-50'
              )}
              aria-label={inputId ? undefined : placeholder}
            />
            <div className="flex items-center justify-end pb-1.5 pr-1">
              <button
                type="button"
                onClick={() => handleSubmit()}
                disabled={!text.trim() || isPending}
                className={cn(
                  'flex size-7 items-center justify-center rounded-full transition-colors duration-150',
                  text.trim() && !isPending
                    ? darkMode
                      ? 'bg-white text-zinc-900 hover:bg-zinc-100'
                      : 'bg-zinc-900 text-white hover:bg-zinc-700'
                    : 'cursor-not-allowed bg-zinc-200 text-zinc-400'
                )}
                aria-label={sendAria}
              >
                <ArrowUp className="size-3" strokeWidth={2} aria-hidden />
              </button>
            </div>
          </div>
        )}
      </div>

      {hasError && (
        <p className="mt-2 text-[11px] text-red-600" role="alert">
          {errorMsg}
        </p>
      )}
    </div>
  )
}
