/**
 * UserCombobox (PR D)
 *
 * Pick a user_id from the set of users that already have curated memories,
 * or type a free-text user_id to surface someone with no memories yet.
 *
 * We deliberately do NOT use the shared `Combobox` because it doesn't
 * support free-text submit; here we drive a `cmdk` Command directly.
 *
 * Hide-on-blur lives on the popover. The text input inside the popover
 * also acts as the new user_id when the operator presses Enter on a query
 * that doesn't match any existing user.
 */

import { Button } from '@/components/ui/Button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useCuratedUsers } from '@/hooks/useCuratedMemory'
import { cn } from '@/lib/utils'
import { Check, ChevronsUpDown, Plus, RefreshCw } from 'lucide-react'
import { useMemo, useState } from 'react'

interface UserOption {
  user_id: string
  count: number
  last_consolidated_at?: string | null
}

export interface UserComboboxProps {
  value: string | null
  onChange: (next: string | null) => void
  placeholder?: string
  className?: string
  /** Optional id, forwarded to the trigger button for label association. */
  id?: string
}

function summarizeOption(option: UserOption): string {
  const parts: string[] = [`${option.count} entr${option.count === 1 ? 'y' : 'ies'}`]
  if (option.last_consolidated_at) parts.push('dreamt')
  return parts.join(' · ')
}

export function UserCombobox({
  value,
  onChange,
  placeholder = 'Select a user…',
  className,
  id,
}: UserComboboxProps) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const { data, isLoading, refetch, isFetching } = useCuratedUsers()

  const options = useMemo<UserOption[]>(() => {
    const users = data?.users ?? []
    return [...users].sort((a, b) => a.user_id.localeCompare(b.user_id))
  }, [data])

  const trimmed = query.trim()
  const trimmedMatchesExisting = options.some((opt) => opt.user_id === trimmed)

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          // biome-ignore lint/a11y/useSemanticElements: combobox pattern same as shared Combobox
          role="combobox"
          aria-expanded={open}
          variant="ghost"
          id={id}
          className={cn(
            'h-10 w-full justify-between rounded-lg bg-muted/50 font-normal hover:bg-muted/80',
            className
          )}
          data-testid="user-combobox-trigger"
        >
          <span className="truncate">{value ?? placeholder}</span>
          <ChevronsUpDown className="size-4 opacity-40" />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-[var(--radix-popover-trigger-width)] rounded-lg border-0 bg-popover p-0 text-popover-foreground shadow-lg"
      >
        <Command shouldFilter>
          <CommandInput
            value={query}
            onValueChange={setQuery}
            placeholder="Search or enter a user_id…"
            data-testid="user-combobox-input"
          />
          <CommandList>
            <CommandEmpty>{isLoading ? 'Loading users…' : 'No matching user.'}</CommandEmpty>
            <CommandGroup heading="Users with memories">
              {options.map((opt) => (
                <CommandItem
                  key={opt.user_id}
                  value={opt.user_id}
                  onSelect={() => {
                    onChange(opt.user_id)
                    setQuery('')
                    setOpen(false)
                  }}
                  data-testid={`user-combobox-option-${opt.user_id}`}
                >
                  <Check
                    className={cn(
                      'mr-2 h-4 w-4',
                      value === opt.user_id ? 'opacity-100' : 'opacity-0'
                    )}
                  />
                  <span className="flex-1 truncate">{opt.user_id}</span>
                  <span className="ml-2 shrink-0 text-[11px] text-muted-foreground">
                    {summarizeOption(opt)}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
            {trimmed.length > 0 && !trimmedMatchesExisting ? (
              <CommandGroup heading="Add new">
                <CommandItem
                  // The label-as-value trick lets cmdk's filter still find this row.
                  value={`__custom__${trimmed}`}
                  onSelect={() => {
                    onChange(trimmed)
                    setQuery('')
                    setOpen(false)
                  }}
                  data-testid="user-combobox-add-custom"
                >
                  <Plus className="mr-2 h-4 w-4" />
                  Use “{trimmed}”
                </CommandItem>
              </CommandGroup>
            ) : null}
          </CommandList>
        </Command>
        <div className="flex items-center justify-between border-t border-border bg-muted/40 px-3 py-2 text-[11px] text-muted-foreground">
          <span>
            {options.length} known user{options.length === 1 ? '' : 's'}
          </span>
          <button
            type="button"
            className="inline-flex items-center gap-1 text-zinc-600 hover:text-zinc-900"
            onClick={() => void refetch()}
            disabled={isFetching}
            data-testid="user-combobox-refresh"
          >
            <RefreshCw className={cn('size-3', isFetching && 'animate-spin')} />
            Refresh
          </button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
