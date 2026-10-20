import { ArrowReloadHorizontalIcon } from '@/components/common/sharpArrowIcons'
import { VestryIcon } from '@/components/icons/VestryIcon'
import type { VestryIconName } from '@/components/icons/vestryIconCatalog'
import {
  Add01Icon,
  AddMoneyCircleIcon,
  Alert02Icon,
  Archive03Icon,
  ArchiveRestoreIcon,
  ArrangeIcon,
  Cancel01Icon,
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
import type { IconSvgElement } from '@hugeicons/react'

const icon = (name: VestryIconName, value: IconSvgElement, className?: string, size = 16) => (
  <VestryIcon name={name} classicIcon={value} size={size} className={className} aria-hidden />
)

// Call sites choose the operation explicitly; never infer it from translated copy.
export const toastIcons = {
  copy: icon('fin_payment_approved', CheckmarkCircle01Icon),
  archive: icon('archive_box', Archive03Icon),
  restore: icon('ui_restore', ArchiveRestoreIcon),
  delete: icon('trash', Delete02Icon),
  undo: icon('ui_back', Undo03Icon),
  add: icon('ui_add', Add01Icon),
  addTransaction: icon('fin_exchange', AddMoneyCircleIcon),
  edit: icon('pencil', PencilEdit01Icon),
  save: icon('save', FloppyDiskIcon),
  budget: icon('ui_budget_gauge', DashboardSpeed01Icon),
  move: icon('folder', FolderTransferIcon),
  organize: icon('ui_categories', ArrangeIcon),
  queue: icon('ui_clock', Clock01Icon),
  pause: icon('status_paused', PauseIcon),
  resume: icon('ui_forward', PlayIcon),
  reset: icon('ui_regenerate', ArrowReloadHorizontalIcon),
  sync: icon('status_syncing', ArrowReloadHorizontalIcon),
  send: icon('send', SentIcon),
  upload: icon('upload', Upload01Icon),
  download: icon('inbox', Download01Icon),
  thumbsUp: icon('ui_thumb_up', ThumbsUpIcon),
  thumbsDown: icon('ui_thumb_down', ThumbsDownIcon),
  verify: icon('fin_payment_approved', CheckmarkCircle01Icon),
}

export const toastStatusIcons = {
  success: icon('fin_payment_approved', CheckmarkCircle01Icon),
  info: icon('bell', InformationCircleIcon),
  warning: icon('ui_warning', Alert02Icon),
  error: icon('ui_close', CancelCircleIcon),
  loading: icon('ui_loading', Loading03Icon, 'animate-spin'),
  close: icon('ui_close', Cancel01Icon, undefined, 12),
}
