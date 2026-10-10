import { Delete02Icon, File02Icon, RepostIcon, Upload02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type ChangeEvent, type DragEvent, useId, useRef, useState } from 'react'

import { Button } from '@/components/ui/Button'
import { cn } from '@/lib/utils'

const MAX_CSV_FILE_BYTES = 25 * 1024 * 1024

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`

  const units = ['KB', 'MB', 'GB']
  let value = bytes / 1024
  let unitIndex = 0

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024
    unitIndex += 1
  }

  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[unitIndex]}`
}

export interface CsvFileDropzoneProps {
  file: File | null
  disabled?: boolean
  onFileChange: (file: File | null) => void
}

export function CsvFileDropzone({ file, disabled = false, onFileChange }: CsvFileDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const dragDepthRef = useRef(0)
  const hintId = useId()
  const errorId = useId()
  const [isDragging, setIsDragging] = useState(false)
  const [validationError, setValidationError] = useState<string | null>(null)

  const openFilePicker = () => {
    if (disabled || !inputRef.current) return
    inputRef.current.value = ''
    inputRef.current.click()
  }

  const selectFile = (nextFile: File) => {
    if (!nextFile.name.trim().toLowerCase().endsWith('.csv')) {
      setValidationError('Choose a .csv file.')
      onFileChange(null)
      return
    }
    if (nextFile.size > MAX_CSV_FILE_BYTES) {
      setValidationError('CSV files must be 25 MB or smaller.')
      onFileChange(null)
      return
    }

    setValidationError(null)
    onFileChange(nextFile)
  }

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const nextFile = event.currentTarget.files?.[0]
    if (nextFile) selectFile(nextFile)
    event.currentTarget.value = ''
  }

  const handleDragEnter = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (disabled) return
    dragDepthRef.current += 1
    setIsDragging(true)
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = disabled ? 'none' : 'copy'
  }

  const handleDragLeave = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (disabled) return
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
    if (dragDepthRef.current === 0) setIsDragging(false)
  }

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    event.stopPropagation()
    dragDepthRef.current = 0
    setIsDragging(false)
    if (disabled) return

    const nextFile = event.dataTransfer.files?.[0]
    if (nextFile) selectFile(nextFile)
  }

  const removeFile = () => {
    if (disabled) return
    setValidationError(null)
    if (inputRef.current) inputRef.current.value = ''
    onFileChange(null)
  }

  return (
    <div>
      <input
        ref={inputRef}
        aria-label="CSV file"
        type="file"
        accept=".csv,text/csv"
        disabled={disabled}
        tabIndex={-1}
        onChange={handleInputChange}
        className="sr-only"
      />
      <div
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={cn(
          'rounded-xl border border-dashed border-border bg-background transition-[background-color,border-color,color] duration-150',
          isDragging && 'border-subtle bg-surface-soft',
          disabled && 'opacity-60'
        )}
      >
        {file ? (
          <div className="flex min-h-20 flex-wrap items-center gap-3 px-4 py-3">
            <HugeiconsIcon
              icon={File02Icon}
              size={18}
              strokeWidth={1.6}
              className="shrink-0 text-subtle"
              aria-hidden
            />
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium tracking-[-0.01em] text-strong">
                {file.name}
              </p>
              <p className="mt-0.5 text-xs text-subtle">{formatFileSize(file.size)}</p>
            </div>
            <div className="ml-auto flex shrink-0 items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={disabled}
                aria-label={`Replace ${file.name}`}
                title="Replace file"
                className="size-8 p-0"
                onClick={openFilePicker}
              >
                <HugeiconsIcon icon={RepostIcon} size={14} strokeWidth={1.7} aria-hidden />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={disabled}
                aria-label={`Remove ${file.name}`}
                title="Remove file"
                className="size-8 p-0 text-muted-foreground hover:text-red-ink"
                onClick={removeFile}
              >
                <HugeiconsIcon icon={Delete02Icon} size={14} strokeWidth={1.7} aria-hidden />
              </Button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            disabled={disabled}
            aria-describedby={validationError ? errorId : hintId}
            onClick={openFilePicker}
            className="flex min-h-28 w-full cursor-pointer flex-col items-center justify-center rounded-xl px-5 py-6 text-center outline-none transition-[background-color,color,box-shadow] duration-150 hover:bg-surface-soft focus-visible:ring-2 focus-visible:ring-border-strong focus-visible:ring-offset-2 disabled:cursor-not-allowed"
          >
            <HugeiconsIcon
              icon={Upload02Icon}
              size={20}
              strokeWidth={1.6}
              className="mb-2 text-muted-foreground"
              aria-hidden
            />
            <span className="text-sm font-medium text-strong">Choose a CSV file</span>
            <span id={hintId} className="mt-1 text-xs text-subtle">
              or drag and drop, up to 25 MB
            </span>
          </button>
        )}
      </div>
      {validationError ? (
        <p id={errorId} role="alert" className="mt-2 text-xs text-red-ink">
          {validationError}
        </p>
      ) : null}
    </div>
  )
}
