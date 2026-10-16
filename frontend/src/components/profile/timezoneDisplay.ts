import { convertOffsetInMinutesToString, findTimeZone } from 'react-timezone-map-select/dist/Util'

export interface TimezoneDisplayParts {
  offset: string
  location: string
}

/** Full selector label shared by profile time-zone controls. */
export function getTimezoneDisplayParts(name: string): TimezoneDisplayParts {
  const timezone = findTimeZone(name)
  if (!timezone) return { offset: 'UTC', location: name }

  return {
    offset: `UTC${convertOffsetInMinutesToString(timezone.rawOffsetInMinutes)}`,
    location: `${timezone.countryName} / ${timezone.mainCities[0]}`,
  }
}
