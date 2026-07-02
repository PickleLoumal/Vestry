export const TRAVEL_SCENARIOS = [
  {
    name: 'Comfort',
    total: '490,000',
    pick: false,
    runway: { before: '36.0 mo', after: '32.6 mo' },
    drag: '-2.4 mo',
  },
  {
    name: 'Base',
    total: '350,000',
    pick: true,
    runway: { before: '36.0 mo', after: '34.4 mo' },
    drag: '-1.2 mo',
  },
  {
    name: 'Ultra',
    total: '650,000',
    pick: false,
    runway: { before: '36.0 mo', after: '30.0 mo' },
    drag: '-4.1 mo',
  },
] as const

export const TRAVEL_SCENARIO_PROMPT =
  'Model a 14-day family trip to Tokyo this June (2 adults, 2 kids) with business class flights and luxury suites matching our standards.'

export const TRAVEL_RECOMMENDATION = {
  title: 'Optimal choice is the Base plan.',
  body: 'I’ve cross-referenced live Tokyo rates against your travel history. The Ultra plan (Aman Suite, First Class) is liquid-supported, but funding its HK$650,000 outlay by trimming equity would trigger an estimated HK$42,000 in capital gains tax and push your portfolio deployment back by 4.1 months. The Base plan at HK$350,000, funded from your accumulated Q2 dividends, leaves your compounding untouched—investment delay stays at 1.2 months while matching your Aman and Cathay business-class standards.',
} as const

export const HOTEL_RESEARCH_DEMO = {
  match: 'You have stayed at Aman properties 4 times',
  name: 'Aman Tokyo',
  location: 'Tokyo, Japan',
  amount: '210,000',
  cadence: '/ 14 nights',
} as const

export const FLIGHT_RESEARCH_DEMO = {
  airlineAlt: 'Cathay Pacific',
  fareType: 'Business (x4)',
  match: 'You have flown this airline 12 times',
  amount: '80,000',
  cadence: '/ 4 pax',
  outbound: {
    date: 'Wed, Jun 18',
    departTime: '08:15',
    departAirport: 'HKG T1',
    duration: '5h 25m',
    arriveTime: '13:40',
    arriveAirport: 'NRT T2',
  },
  inbound: {
    date: 'Sat, Jun 28',
    departTime: '16:25',
    departAirport: 'NRT T2',
    duration: '5h 35m',
    arriveTime: '21:00',
    arriveAirport: 'HKG T1',
  },
} as const

export const DINING_TRANSPORT_DEMO = {
  title: 'Dining & local transport',
  match: 'Estimated from your Tokyo spend history',
  amount: '60,000',
  cadence: '/ 14 days',
} as const

export const TRAVEL_SOURCE_STACK = ['booking.com', 'cathaypacific.com', 'japan-guide.com'] as const

export const TRAVEL_SOURCE_COUNT = 8
