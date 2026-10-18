import {
  Add01Icon,
  AddMoneyCircleIcon,
  Alert02Icon,
  Archive03Icon,
  ArchiveRestoreIcon,
  ArrangeIcon,
  CancelCircleIcon,
  CheckmarkCircle01Icon,
  Clock01Icon,
  DashboardSpeed01Icon,
  Delete02Icon,
  Download01Icon,
  FloppyDiskIcon,
  FolderTransferIcon,
  InformationCircleIcon,
  Loading03Icon,
  PauseIcon,
  PencilEdit01Icon,
  PlayIcon,
  SentIcon,
  ThumbsDownIcon,
  ThumbsUpIcon,
  Undo03Icon,
  Upload01Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { CircleCheck } from '@/components/icons/AppIcons'
import { ArrowReloadHorizontalIcon } from '@/components/common/sharpArrowIcons'

const icon = (value: IconSvgElement) => (
  <HugeiconsIcon icon={value} size={16} strokeWidth={1.5} aria-hidden />
)

// Call sites choose the operation explicitly; never infer it from translated copy.
export const toastIcons = {
  copy: <CircleCheck className="size-4" aria-hidden />,
  archive: icon(Archive03Icon),
  restore: icon(ArchiveRestoreIcon),
  delete: icon(Delete02Icon),
  undo: icon(Undo03Icon),
  add: icon(Add01Icon),
  addTransaction: icon(AddMoneyCircleIcon),
  edit: icon(PencilEdit01Icon),
  save: icon(FloppyDiskIcon),
  budget: icon(DashboardSpeed01Icon),
  move: icon(FolderTransferIcon),
  organize: icon(ArrangeIcon),
  queue: icon(Clock01Icon),
  pause: icon(PauseIcon),
  resume: icon(PlayIcon),
  reset: icon(ArrowReloadHorizontalIcon),
  sync: icon(ArrowReloadHorizontalIcon),
  send: icon(SentIcon),
  upload: icon(Upload01Icon),
  download: icon(Download01Icon),
  thumbsUp: icon(ThumbsUpIcon),
  thumbsDown: icon(ThumbsDownIcon),
  verify: icon(CheckmarkCircle01Icon),
}

export const toastStatusIcons = {
  success: icon(CheckmarkCircle01Icon),
  info: icon(InformationCircleIcon),
  warning: icon(Alert02Icon),
  error: icon(CancelCircleIcon),
  loading: (
    <HugeiconsIcon
      icon={Loading03Icon}
      size={16}
      strokeWidth={1.5}
      className="animate-spin"
      aria-hidden
    />
  ),
}
