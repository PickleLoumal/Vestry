import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'

import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

const ZOOM_RAMP = [25, 33, 50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300, 400, 500]

const previewControlClassName =
  'electron-no-drag pointer-events-auto flex h-10 min-w-10 cursor-pointer items-center justify-center rounded-full bg-background/95 px-3 text-foreground shadow-md ring-1 ring-black/5 backdrop-blur-sm transition-transform hover:bg-muted hover:ring-border-strong focus:outline-none focus-visible:ring-2 focus-visible:ring-border-strong active:scale-95 disabled:cursor-not-allowed disabled:opacity-50'

function ClosePreviewIcon({ className }: { className?: string }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: recovered source icon is decorative inside a labelled button
    <svg
      width="21"
      height="21"
      viewBox="0 0 21 21"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M14.6549 5.57307C14.9283 5.2997 15.3718 5.2997 15.6451 5.57307C15.9185 5.84643 15.9185 6.28993 15.6451 6.5633L11.3903 10.8182L15.6451 15.0731L15.735 15.1834C15.9141 15.4551 15.8842 15.8242 15.6451 16.0633C15.4061 16.3024 15.0369 16.3322 14.7653 16.1531L14.6549 16.0633L10.4 11.8084L6.14515 16.0633C5.87178 16.3367 5.42828 16.3367 5.15492 16.0633C4.88155 15.7899 4.88155 15.3464 5.15492 15.0731L9.4098 10.8182L5.15492 6.5633L5.06507 6.45295C4.88597 6.18128 4.91584 5.81214 5.15492 5.57307C5.39399 5.33399 5.76313 5.30413 6.0348 5.48322L6.14515 5.57307L10.4 9.82795L14.6549 5.57307Z"
        fill="currentColor"
      />
    </svg>
  )
}

function DownloadPreviewIcon({ className }: { className?: string }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: recovered source icon is decorative inside a labelled button
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M2.66831 12.6664V12.5004C2.66831 12.1331 2.96607 11.8353 3.33334 11.8353C3.70061 11.8353 3.99838 12.1331 3.99838 12.5004V12.6664C3.99838 13.3773 3.99929 13.8708 4.03061 14.2543C4.0613 14.6299 4.11812 14.8414 4.19858 14.9994L4.26889 15.1263C4.4452 15.4138 4.69823 15.6482 5.00034 15.8021L5.13022 15.8578C5.27399 15.9092 5.4635 15.9471 5.74545 15.9701C6.12897 16.0014 6.62231 16.0013 7.33334 16.0013H12.6664C13.3772 16.0013 13.8708 16.0014 14.2542 15.9701C14.6296 15.9394 14.8414 15.8825 14.9994 15.8021L15.1263 15.7308C15.4137 15.5545 15.6482 15.3014 15.8021 14.9994L15.8578 14.8695C15.9092 14.7258 15.947 14.5361 15.9701 14.2543C16.0014 13.8708 16.0013 13.3772 16.0013 12.6664V12.5004C16.0013 12.1332 16.2992 11.8355 16.6664 11.8353C17.0336 11.8353 17.3314 12.1331 17.3314 12.5004V12.6664C17.3314 13.3554 17.332 13.9125 17.2953 14.3627C17.2625 14.7636 17.1975 15.1248 17.0531 15.4613L16.9867 15.6039C16.7212 16.1248 16.3173 16.5606 15.8216 16.8646L15.6039 16.9867C15.2271 17.1787 14.8206 17.2579 14.3626 17.2953C13.9124 17.3321 13.3554 17.3314 12.6664 17.3314H7.33334C6.64425 17.3314 6.0873 17.3321 5.63706 17.2953C5.23651 17.2626 4.87562 17.1982 4.5394 17.0541L4.39682 16.9867C3.8757 16.7212 3.4392 16.3175 3.1351 15.8217L3.01303 15.6039C2.82106 15.2271 2.74186 14.8207 2.70444 14.3627C2.66767 13.9125 2.66831 13.3554 2.66831 12.6664ZM9.3353 3.33337C9.3353 2.9661 9.63307 2.66833 10.0003 2.66833C10.3675 2.66851 10.6654 2.96621 10.6654 3.33337V10.8939L12.8626 8.69666L12.9671 8.61169C13.2253 8.44097 13.5767 8.4693 13.804 8.69666C14.0634 8.95633 14.0635 9.37748 13.804 9.63708L10.4701 12.9701C10.3454 13.0947 10.1766 13.1653 10.0003 13.1654C9.82397 13.1654 9.65434 13.0948 9.52963 12.9701L6.19663 9.63708L6.11166 9.53259C5.9411 9.27445 5.96934 8.92394 6.19663 8.69666C6.42392 8.46937 6.77442 8.44113 7.03256 8.61169L7.13705 8.69666L9.3353 10.8949V3.33337Z"
        fill="currentColor"
      />
    </svg>
  )
}

function PreviousPreviewIcon({ className }: { className?: string }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: recovered source icon is decorative inside a labelled button
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M8.8011 3.611C9.05912 3.44087 9.40989 3.46898 9.63703 3.69596C9.89673 3.95566 9.89673 4.37767 9.63703 4.63737L4.93977 9.33463H16.6663L16.8011 9.34831C17.1038 9.41043 17.3312 9.67859 17.3314 9.99967C17.3314 10.3209 17.1039 10.5888 16.8011 10.651L16.6663 10.6647H4.93879L9.63703 15.363L9.722 15.4674C9.89241 15.7255 9.86413 16.0761 9.63703 16.3034C9.40981 16.5306 9.05921 16.5587 8.8011 16.3883L8.69661 16.3034L2.86262 10.4704C2.60319 10.2108 2.6033 9.78962 2.86262 9.52995L8.69661 3.69596L8.8011 3.611Z"
        fill="currentColor"
      />
    </svg>
  )
}

function ZoomOutPreviewIcon({ className }: { className?: string }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: recovered source icon is decorative inside a labelled button
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M3.5 10.0002C3.5 9.63297 3.79777 9.33521 4.16504 9.33521H15.835C16.2022 9.33521 16.5 9.63297 16.5 10.0002C16.5 10.3675 16.2022 10.6652 15.835 10.6652H4.16504C3.79777 10.6652 3.5 10.3675 3.5 10.0002Z"
        fill="currentColor"
      />
    </svg>
  )
}

function ZoomInPreviewIcon({ className }: { className?: string }) {
  return (
    // biome-ignore lint/a11y/noSvgWithoutTitle: recovered source icon is decorative inside a labelled button
    <svg
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M9.33496 16.5V10.665H3.5C3.13273 10.665 2.83496 10.3673 2.83496 10C2.83496 9.63273 3.13273 9.33496 3.5 9.33496H9.33496V3.5C9.33496 3.13273 9.63273 2.83496 10 2.83496C10.3673 2.83496 10.665 3.13273 10.665 3.5V9.33496H16.5L16.6338 9.34863C16.9369 9.41057 17.165 9.67857 17.165 10C17.165 10.3214 16.9369 10.5894 16.6338 10.6514L16.5 10.665H10.665V16.5C10.665 16.8673 10.3673 17.165 10 17.165C9.63273 17.165 9.33496 16.8673 9.33496 16.5Z"
        fill="currentColor"
      />
    </svg>
  )
}

function nextZoom(current: number, direction: 'in' | 'out', fitZoom: number) {
  const ramp = [...ZOOM_RAMP, fitZoom]
    .filter((value, index, values) => values.indexOf(value) === index)
    .sort((a, b) => a - b)
  if (direction === 'in') return ramp.find((value) => value > current) ?? ramp.at(-1) ?? current
  return [...ramp].reverse().find((value) => value < current) ?? ramp[0] ?? current
}

function downloadImage(src: string, filename: string) {
  const anchor = document.createElement('a')
  anchor.href = src
  anchor.download = filename || 'image'
  anchor.style.display = 'none'
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
}

interface ImagePreviewDialogProps {
  src: string
  alt: string
  filename: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onPreviousImage?: () => void
  onNextImage?: () => void
  disableOpenAnimation?: boolean
  triggerContent: ReactNode
}

export function ImagePreviewDialog({
  src,
  alt,
  filename,
  open,
  onOpenChange,
  onPreviousImage,
  onNextImage,
  disableOpenAnimation = false,
  triggerContent,
}: ImagePreviewDialogProps) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const [naturalSize, setNaturalSize] = useState<{
    src: string
    width: number
    height: number
  } | null>(null)
  const [viewportSize, setViewportSize] = useState<{ width: number; height: number } | null>(null)
  const [zoomPercent, setZoomPercent] = useState<number | null>(null)

  const measureViewport = useCallback((node: HTMLDivElement | null) => {
    viewportRef.current = node
    if (!node) return
    const { width, height } = node.getBoundingClientRect()
    setViewportSize({ width, height })
  }, [])

  useEffect(() => {
    const node = viewportRef.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => measureViewport(node))
    observer.observe(node)
    return () => observer.disconnect()
  }, [measureViewport])

  useEffect(() => {
    if (!open) setZoomPercent(null)
  }, [open])

  const fitZoom = useMemo(() => {
    if (!naturalSize || naturalSize.src !== src || !viewportSize) return null
    const scale = Math.min(
      1,
      viewportSize.width / naturalSize.width,
      viewportSize.height / naturalSize.height
    )
    return !Number.isFinite(scale) || scale <= 0 ? null : scale * 100
  }, [naturalSize, src, viewportSize])

  const currentZoom = zoomPercent ?? fitZoom
  const zoomRamp = useMemo(
    () =>
      [...ZOOM_RAMP, ...(fitZoom == null ? [] : [fitZoom])]
        .filter((value, index, values) => values.indexOf(value) === index)
        .sort((a, b) => a - b),
    [fitZoom]
  )
  const canZoomOut = currentZoom != null && currentZoom > (zoomRamp[0] ?? currentZoom)
  const canZoomIn = currentZoom != null && currentZoom < (zoomRamp.at(-1) ?? currentZoom)
  const zoomStyle =
    !naturalSize || naturalSize.src !== src || currentZoom == null
      ? undefined
      : {
          width: `${naturalSize.width * (currentZoom / 100)}px`,
          height: `${naturalSize.height * (currentZoom / 100)}px`,
        }

  const handleDialogKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.defaultPrevented) return
    const target = event.target
    if (
      target instanceof HTMLElement &&
      target.closest('input, textarea, select, [contenteditable="true"]')
    )
      return
    if (event.key === 'ArrowLeft' && onPreviousImage) {
      event.preventDefault()
      event.stopPropagation()
      onPreviousImage()
    }
    if (event.key === 'ArrowRight' && onNextImage) {
      event.preventDefault()
      event.stopPropagation()
      onNextImage()
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} modal>
      <DialogTrigger asChild>{triggerContent}</DialogTrigger>
      <DialogContent
        aria-label="Image preview"
        aria-describedby={undefined}
        showClose={false}
        motion="none"
        overlayClassName={cn('!z-[300] !bg-black/90', disableOpenAnimation && '!animate-none')}
        className={cn(
          'pointer-events-none fixed inset-0 !left-0 !top-0 !z-[300] !block h-[100dvh] !w-screen !max-w-none !translate-x-0 !translate-y-0 !overflow-visible !rounded-none !bg-transparent !p-0 !shadow-none !ring-0 !backdrop-blur-none !outline-none',
          disableOpenAnimation && '!animate-none'
        )}
        onEscapeKeyDown={(event) => event.stopPropagation()}
        onKeyDown={handleDialogKeyDown}
      >
        <div
          className="pointer-events-auto relative flex size-full flex-col items-center justify-center pb-8 pt-12 px-4 sm:px-8"
          onPointerDown={(event) => {
            if (event.target === event.currentTarget) onOpenChange(false)
          }}
        >
          <div className="absolute right-3 top-3 z-10 flex items-center gap-2">
            <button
              type="button"
              className={previewControlClassName}
              aria-label="Download image"
              onPointerDown={(event) => {
                event.preventDefault()
                event.stopPropagation()
              }}
              onClick={(event) => {
                event.stopPropagation()
                downloadImage(src, filename)
              }}
            >
              <DownloadPreviewIcon className="size-4" />
            </button>
            <DialogClose asChild>
              <button
                type="button"
                className={previewControlClassName}
                aria-label="Close image preview"
                onPointerDown={(event) => {
                  event.preventDefault()
                  event.stopPropagation()
                  onOpenChange(false)
                }}
              >
                <ClosePreviewIcon className="size-[18px]" />
              </button>
            </DialogClose>
          </div>

          {onPreviousImage ? (
            <button
              type="button"
              className={cn(
                previewControlClassName,
                'absolute left-3 top-1/2 z-10 -translate-y-1/2 p-0'
              )}
              aria-label="Previous image"
              onClick={(event) => {
                event.stopPropagation()
                setZoomPercent(null)
                onPreviousImage()
              }}
            >
              <PreviousPreviewIcon className="size-[18px]" />
            </button>
          ) : null}
          {onNextImage ? (
            <button
              type="button"
              className={cn(
                previewControlClassName,
                'absolute right-3 top-1/2 z-10 -translate-y-1/2 p-0'
              )}
              aria-label="Next image"
              onClick={(event) => {
                event.stopPropagation()
                setZoomPercent(null)
                onNextImage()
              }}
            >
              <PreviousPreviewIcon className="size-[18px] rotate-180" />
            </button>
          ) : null}

          <div
            ref={measureViewport}
            data-testid="image-preview-dismiss-area"
            className="flex min-h-0 w-full flex-1 touch-none items-start justify-start overflow-auto"
            onPointerDown={(event) => {
              if (event.target === event.currentTarget) onOpenChange(false)
            }}
          >
            <DialogTitle className="sr-only">Image preview</DialogTitle>
            <img
              key={src}
              src={src}
              alt={alt}
              className={cn(
                'm-auto rounded-lg object-contain',
                zoomStyle ? 'block max-w-none' : 'max-h-full max-w-full'
              )}
              style={zoomStyle}
              draggable={false}
              referrerPolicy="no-referrer"
              onPointerDown={(event) => event.stopPropagation()}
              onLoad={(event) => {
                const image = event.currentTarget
                if (image.naturalWidth > 0 && image.naturalHeight > 0) {
                  setNaturalSize({
                    src,
                    width: image.naturalWidth,
                    height: image.naturalHeight,
                  })
                }
              }}
            />
          </div>

          <div className="z-10 mt-5 flex max-w-[min(48rem,calc(100vw-2rem))] flex-col items-center gap-3 text-white">
            <div className="flex items-center gap-1 rounded-full bg-background/95 p-1 text-foreground shadow-md ring-1 ring-black/5 backdrop-blur-sm">
              <button
                type="button"
                className="electron-no-drag flex size-9 cursor-pointer items-center justify-center rounded-full bg-zinc-950/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:cursor-not-allowed disabled:opacity-50"
                aria-label="Zoom out image"
                disabled={!canZoomOut}
                onClick={() => {
                  if (currentZoom != null && fitZoom != null) {
                    setZoomPercent(nextZoom(currentZoom, 'out', fitZoom))
                  }
                }}
              >
                <ZoomOutPreviewIcon className="size-4" />
              </button>
              <div className="electron-no-drag flex min-w-16 items-center justify-center px-2 text-center text-sm tabular-nums">
                <span>{currentZoom == null ? null : `${Math.round(currentZoom)}%`}</span>
              </div>
              <button
                type="button"
                className="electron-no-drag flex size-9 cursor-pointer items-center justify-center rounded-full bg-zinc-950/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:cursor-not-allowed disabled:opacity-50"
                aria-label="Zoom in image"
                disabled={!canZoomIn}
                onClick={() => {
                  if (currentZoom != null && fitZoom != null) {
                    setZoomPercent(nextZoom(currentZoom, 'in', fitZoom))
                  }
                }}
              >
                <ZoomInPreviewIcon className="size-4" />
              </button>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
