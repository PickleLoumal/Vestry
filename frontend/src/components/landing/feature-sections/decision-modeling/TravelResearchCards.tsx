import cathayPacificLogoUrl from '@/assets/cathay-pacific-logo.svg'
import shinjukuHotelRoomUrl from '@/assets/shinjuku-hotel-room.png'
import tokyoMapUrl from '@/assets/tokyo-map.png'

import {
  DINING_TRANSPORT_DEMO,
  FLIGHT_RESEARCH_DEMO,
  HOTEL_RESEARCH_DEMO,
  TRAVEL_SOURCE_COUNT,
  TRAVEL_SOURCE_STACK,
} from '../demo-data/travel'
import { HkdAmount } from '../shared/HkdAmount'
import { MatchBadge } from '../shared/MatchBadge'
import { SourceIconStack } from '../shared/SourceIconStack'

function HotelCheckCard() {
  return (
    <div className="flex items-start gap-4 rounded-2xl bg-background p-3 ring-1 ring-foreground/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      <img
        src={shinjukuHotelRoomUrl}
        alt="Aman Tokyo Deluxe Suite"
        className="size-[4.75rem] shrink-0 rounded object-cover outline outline-1 outline-black/10"
        loading="lazy"
      />
      <div className="min-w-0 flex-1">
        <div className="mb-2">
          <MatchBadge>{HOTEL_RESEARCH_DEMO.match}</MatchBadge>
        </div>
        <div className="flex items-end justify-between gap-3">
          <div className="min-w-0">
            <div className="truncate text-[14px] font-medium tracking-tight text-foreground">
              {HOTEL_RESEARCH_DEMO.name}
            </div>
            <div className="mt-0.5 text-[11px] tracking-tight text-subtle">
              {HOTEL_RESEARCH_DEMO.location}
            </div>
          </div>
          <span className="flex shrink-0 items-baseline gap-1.5">
            <span className="text-[15px] font-medium tracking-tight text-foreground">
              <HkdAmount amount={HOTEL_RESEARCH_DEMO.amount} />
            </span>
            <span className="text-[11px] proportional-nums tracking-tight text-subtle">
              {HOTEL_RESEARCH_DEMO.cadence}
            </span>
          </span>
        </div>
      </div>
    </div>
  )
}

function FlightCheckCard() {
  const notchY = 54
  const notchRadius = 8
  const notchMask =
    `radial-gradient(circle ${notchRadius}px at 0 calc(100% - ${notchY}px), transparent ${notchRadius}px, #000 ${notchRadius + 0.5}px),` +
    `radial-gradient(circle ${notchRadius}px at 100% calc(100% - ${notchY}px), transparent ${notchRadius}px, #000 ${notchRadius + 0.5}px)`

  return (
    <div className="[filter:drop-shadow(0_1px_2px_rgba(0,0,0,0.04))_drop-shadow(0_8px_28px_rgba(0,0,0,0.06))]">
      <div
        className="relative rounded-[18px] border border-foreground/[0.06] bg-background px-4 pt-4"
        style={{
          WebkitMaskImage: notchMask,
          maskImage: notchMask,
          WebkitMaskComposite: 'source-in',
          maskComposite: 'intersect',
          paddingBottom: `${notchY + 16}px`,
        }}
      >
        <div className="flex items-start justify-between gap-5">
          <div className="min-w-0">
            <div className="text-[10px] tracking-tight text-subtle">Airlines</div>
            <img
              src={cathayPacificLogoUrl}
              alt={FLIGHT_RESEARCH_DEMO.airlineAlt}
              className="mt-1 h-4 w-[118px] object-contain object-left"
              loading="lazy"
            />
          </div>
          <div className="shrink-0 text-right">
            <div className="text-[10px] tracking-tight text-subtle">Fare Type</div>
            <div className="mt-1 text-[13px] font-medium leading-none tracking-tight text-foreground">
              {FLIGHT_RESEARCH_DEMO.fareType}
            </div>
          </div>
        </div>

        <div className="mt-4 flex items-end justify-between gap-3">
          <div className="min-w-[64px]">
            <div className="text-[10px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.outbound.date}
            </div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-foreground">
              {FLIGHT_RESEARCH_DEMO.outbound.departTime}
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.outbound.departAirport}
            </div>
          </div>
          <div className="flex min-w-0 flex-1 items-center self-center px-1">
            <span className="h-px flex-1 border-t border-dashed border-border-strong" aria-hidden />
            <span className="mx-2 shrink-0 text-[10px] tabular-nums tracking-tight text-muted-foreground">
              {FLIGHT_RESEARCH_DEMO.outbound.duration}
            </span>
            <span className="h-px flex-1 border-t border-dashed border-border-strong" aria-hidden />
          </div>
          <div className="min-w-[64px] text-right">
            <div className="text-[10px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.outbound.date}
            </div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-foreground">
              {FLIGHT_RESEARCH_DEMO.outbound.arriveTime}
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.outbound.arriveAirport}
            </div>
          </div>
        </div>

        <div className="my-3.5 border-t border-dashed border-border-soft" />

        <div className="flex items-end justify-between gap-3">
          <div className="min-w-[64px]">
            <div className="text-[10px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.inbound.date}
            </div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-foreground">
              {FLIGHT_RESEARCH_DEMO.inbound.departTime}
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.inbound.departAirport}
            </div>
          </div>
          <div className="flex min-w-0 flex-1 items-center self-center px-1">
            <span className="h-px flex-1 border-t border-dashed border-border-strong" aria-hidden />
            <span className="mx-2 shrink-0 text-[10px] tabular-nums tracking-tight text-muted-foreground">
              {FLIGHT_RESEARCH_DEMO.inbound.duration}
            </span>
            <span className="h-px flex-1 border-t border-dashed border-border-strong" aria-hidden />
          </div>
          <div className="min-w-[64px] text-right">
            <div className="text-[10px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.inbound.date}
            </div>
            <div className="mt-1 text-[23px] font-medium leading-none tabular-nums tracking-tight text-foreground">
              {FLIGHT_RESEARCH_DEMO.inbound.arriveTime}
            </div>
            <div className="mt-1.5 text-[11px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.inbound.arriveAirport}
            </div>
          </div>
        </div>

        <div
          className="pointer-events-none absolute inset-x-4 border-t border-dashed border-border"
          style={{ bottom: `${notchY}px` }}
          aria-hidden
        />
        <div
          className="absolute inset-x-4 flex items-center gap-2 pt-3.5"
          style={{ bottom: '16px', height: `${notchY - 16}px` }}
        >
          <MatchBadge>{FLIGHT_RESEARCH_DEMO.match}</MatchBadge>
          <span className="ml-auto flex items-baseline gap-1">
            <span className="text-[15px] font-medium tracking-tight text-foreground">
              <HkdAmount amount={FLIGHT_RESEARCH_DEMO.amount} className="proportional-nums" />
            </span>
            <span className="text-[10px] tracking-tight text-subtle">
              {FLIGHT_RESEARCH_DEMO.cadence}
            </span>
          </span>
        </div>
      </div>
    </div>
  )
}

function DiningTransportCard() {
  return (
    <div className="relative flex min-h-[180px] flex-col justify-end overflow-hidden rounded-2xl bg-background ring-1 ring-foreground/5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_28px_rgba(0,0,0,0.06)]">
      <div className="pointer-events-none absolute inset-0" aria-hidden>
        <img
          src={tokyoMapUrl}
          alt=""
          className="size-full object-cover object-[center_58%] opacity-60"
          loading="lazy"
        />
      </div>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-full bg-gradient-to-t from-background via-background/95 to-transparent" />
      <div className="relative p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-[13px] font-medium tracking-tight text-foreground">
              {DINING_TRANSPORT_DEMO.title}
            </div>
            <div className="mt-1">
              <MatchBadge>{DINING_TRANSPORT_DEMO.match}</MatchBadge>
            </div>
          </div>
          <span className="shrink-0 flex items-baseline gap-1 text-right">
            <span className="text-[15px] font-medium tracking-tight text-foreground">
              <HkdAmount amount={DINING_TRANSPORT_DEMO.amount} className="proportional-nums" />
            </span>
            <span className="text-[10px] tracking-tight text-subtle">
              {DINING_TRANSPORT_DEMO.cadence}
            </span>
          </span>
        </div>
      </div>
    </div>
  )
}

export function TravelResearchFooter() {
  return (
    <div className="flex flex-col gap-3">
      <HotelCheckCard />
      <FlightCheckCard />
      <DiningTransportCard />
    </div>
  )
}

export function TravelSourcesStack() {
  return <SourceIconStack domains={TRAVEL_SOURCE_STACK} count={TRAVEL_SOURCE_COUNT} />
}
