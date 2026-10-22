import { HugeiconsIcon, type HugeiconsIconProps, type IconSvgElement } from '@hugeicons/react'
import { forwardRef, type ForwardRefExoticComponent, type RefAttributes } from 'react'
import { systemIconStrokeWidth } from './systemIconWeight'
import {
  Lock as LockData,
  LayoutGrid as LayoutGridData,
  Globe as GlobeData,
  Database as DatabaseData,
  Layers as LayersData,
  Menu as MenuData,
  TrendingDown as TrendingDownData,
  Activity as ActivityData,
  Archive as ArchiveData,
  ArrowDownLeft as ArrowDownLeftData,
  ArrowRight as ArrowRightData,
  ArrowUp as ArrowUpData,
  Banknote as BanknoteData,
  BookOpen as BookOpenData,
  BookPlus as BookPlusData,
  BubbleChatQuestionIcon as BubbleChatQuestionIconData,
  Calculator as CalculatorData,
  CalendarDays as CalendarDaysData,
  Check as CheckData,
  ChevronDown as ChevronDownData,
  ChevronLeft as ChevronLeftData,
  ChevronRight as ChevronRightData,
  ChevronUp as ChevronUpData,
  Circle as CircleData,
  CircleCheck as CircleCheckData,
  CircleX as CircleXData,
  Clock as ClockData,
  Clock3 as Clock3Data,
  Coffee as CoffeeData,
  CreditCard as CreditCardData,
  FileArchive as FileArchiveData,
  FileCode as FileCodeData,
  FileImage as FileImageData,
  FileScriptIcon as FileScriptIconData,
  FileSpreadsheetIcon as FileSpreadsheetIconData,
  FileText as FileTextData,
  Gift as GiftData,
  Heart as HeartData,
  HelpCircleIcon as HelpCircleIconData,
  Home as HomeData,
  Landmark as LandmarkData,
  LoaderCircle as LoaderCircleData,
  Loading03Icon as Loading03IconData,
  MoreHorizontal as MoreHorizontalData,
  Pencil as PencilData,
  Pipette as PipetteData,
  Plane as PlaneData,
  PlaneTakeoff as PlaneTakeoffData,
  Play as PlayData,
  Plus as PlusData,
  Radio as RadioData,
  Receipt as ReceiptData,
  Search as SearchData,
  Shirt as ShirtData,
  ShoppingBag as ShoppingBagData,
  Smartphone as SmartphoneData,
  SpoonAndForkIcon as SpoonAndForkIconData,
  Star as StarData,
  TrainFront as TrainFrontData,
  Trash2 as Trash2Data,
  TrendingUp as TrendingUpData,
  UnavailableIcon as UnavailableIconData,
  Users as UsersData,
  Utensils as UtensilsData,
  Wallet as WalletData,
  X as XData,
  Zap as ZapData,
} from '@hugeicons/core-free-icons'

export type AppIconProps = Omit<HugeiconsIconProps, 'icon' | 'ref'>
export type AppIconComponent = ForwardRefExoticComponent<
  AppIconProps & RefAttributes<SVGSVGElement>
>

/** App-owned control icons. Category artwork is resolved separately to the Vestry library. */
function controlIcon(name: string, icon: IconSvgElement): AppIconComponent {
  const Component = forwardRef<SVGSVGElement, AppIconProps>(function ControlIcon(
    { size = 24, strokeWidth = 2, ...props },
    ref
  ) {
    return (
      <HugeiconsIcon
        ref={ref}
        icon={icon}
        size={size}
        strokeWidth={systemIconStrokeWidth(strokeWidth)}
        aria-hidden="true"
        {...props}
      />
    )
  })
  Component.displayName = name
  return Component
}

export const Archive = controlIcon('Archive', ArchiveData)
export const ArrowDownLeft = controlIcon('ArrowDownLeft', ArrowDownLeftData)
export const ArrowRight = controlIcon('ArrowRight', ArrowRightData)
export const ArrowUp = controlIcon('ArrowUp', ArrowUpData)
export const Banknote = controlIcon('Banknote', BanknoteData)
export const BookOpen = controlIcon('BookOpen', BookOpenData)
export const BookPlus = controlIcon('BookPlus', BookPlusData)
export const Calculator = controlIcon('Calculator', CalculatorData)
export const CalendarDays = controlIcon('CalendarDays', CalendarDaysData)
export const Check = controlIcon('Check', CheckData)
export const ChevronDown = controlIcon('ChevronDown', ChevronDownData)
export const ChevronDownIcon = controlIcon('ChevronDownIcon', ChevronDownData)
export const ChevronLeft = controlIcon('ChevronLeft', ChevronLeftData)
export const ChevronLeftIcon = controlIcon('ChevronLeftIcon', ChevronLeftData)
export const ChevronRight = controlIcon('ChevronRight', ChevronRightData)
export const ChevronRightIcon = controlIcon('ChevronRightIcon', ChevronRightData)
export const ChevronUp = controlIcon('ChevronUp', ChevronUpData)
export const Circle = controlIcon('Circle', CircleData)
export const CircleCheck = controlIcon('CircleCheck', CircleCheckData)
export const CircleSlash = controlIcon('CircleSlash', UnavailableIconData)
export const CircleX = controlIcon('CircleX', CircleXData)
export const Clock = controlIcon('Clock', ClockData)
export const Clock3 = controlIcon('Clock3', Clock3Data)
export const Coffee = controlIcon('Coffee', CoffeeData)
export const CreditCard = controlIcon('CreditCard', CreditCardData)
export const FileArchive = controlIcon('FileArchive', FileArchiveData)
export const FileCode = controlIcon('FileCode', FileCodeData)
export const FileImage = controlIcon('FileImage', FileImageData)
export const FileJson = controlIcon('FileJson', FileScriptIconData)
export const FileSpreadsheet = controlIcon('FileSpreadsheet', FileSpreadsheetIconData)
export const FileText = controlIcon('FileText', FileTextData)
export const ForkKnife = controlIcon('ForkKnife', SpoonAndForkIconData)
export const Gift = controlIcon('Gift', GiftData)
export const Heart = controlIcon('Heart', HeartData)
export const HelpCircle = controlIcon('HelpCircle', HelpCircleIconData)
export const Home = controlIcon('Home', HomeData)
export const Landmark = controlIcon('Landmark', LandmarkData)
export const Loader2 = controlIcon('Loader2', Loading03IconData)
export const LoaderCircle = controlIcon('LoaderCircle', LoaderCircleData)
export const MessageCircleQuestion = controlIcon(
  'MessageCircleQuestion',
  BubbleChatQuestionIconData
)
export const MoreHorizontal = controlIcon('MoreHorizontal', MoreHorizontalData)
export const Pencil = controlIcon('Pencil', PencilData)
export const Pipette = controlIcon('Pipette', PipetteData)
export const Plane = controlIcon('Plane', PlaneData)
export const PlaneTakeoff = controlIcon('PlaneTakeoff', PlaneTakeoffData)
export const Play = controlIcon('Play', PlayData)
export const Plus = controlIcon('Plus', PlusData)
export const Radio = controlIcon('Radio', RadioData)
export const Receipt = controlIcon('Receipt', ReceiptData)
export const Search = controlIcon('Search', SearchData)
export const Shirt = controlIcon('Shirt', ShirtData)
export const ShoppingBag = controlIcon('ShoppingBag', ShoppingBagData)
export const Smartphone = controlIcon('Smartphone', SmartphoneData)
export const Star = controlIcon('Star', StarData)
export const TrainFront = controlIcon('TrainFront', TrainFrontData)
export const Trash2 = controlIcon('Trash2', Trash2Data)
export const TrendingUp = controlIcon('TrendingUp', TrendingUpData)
export const Users = controlIcon('Users', UsersData)
export const Utensils = controlIcon('Utensils', UtensilsData)
export const Wallet = controlIcon('Wallet', WalletData)
export const X = controlIcon('X', XData)
export const Zap = controlIcon('Zap', ZapData)
export const Lock = controlIcon('Lock', LockData)
export const LayoutGrid = controlIcon('LayoutGrid', LayoutGridData)
export const Globe = controlIcon('Globe', GlobeData)
export const Database = controlIcon('Database', DatabaseData)
export const Layers = controlIcon('Layers', LayersData)
export const Menu = controlIcon('Menu', MenuData)
export const TrendingDown = controlIcon('TrendingDown', TrendingDownData)
export const Activity = controlIcon('Activity', ActivityData)
