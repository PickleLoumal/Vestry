export type ElectronTitlebarRect = {
  x: number
  y: number
  width: number
  height: number
}

export type ElectronTitlebarGeometry = {
  controlsVisible: boolean
  toggleLeftPx: number
  navigationLeftPx: number
  toolbarClearPx: number
}

const WINDOWED_TRAFFIC_LIGHT_AREA_X_FALLBACK_PX = 78
const TITLEBAR_TOGGLE_GAP_PX = 6
export const TITLEBAR_TOGGLE_WIDTH_PX = 32
const TITLEBAR_TOGGLE_TO_NAVIGATION_GAP_PX = 12
export const TITLEBAR_NAVIGATION_WIDTH_PX = 66
export const TITLEBAR_TRAILING_GAP_PX = 8
const FULLSCREEN_LEFT_GUTTER_PX = 8

function geometryFromToggleLeft(
  controlsVisible: boolean,
  toggleLeftPx: number
): ElectronTitlebarGeometry {
  const navigationLeftPx =
    toggleLeftPx + TITLEBAR_TOGGLE_WIDTH_PX + TITLEBAR_TOGGLE_TO_NAVIGATION_GAP_PX

  return {
    controlsVisible,
    toggleLeftPx,
    navigationLeftPx,
    toolbarClearPx: navigationLeftPx + TITLEBAR_NAVIGATION_WIDTH_PX + TITLEBAR_TRAILING_GAP_PX,
  }
}

const FULLSCREEN_GEOMETRY = geometryFromToggleLeft(false, FULLSCREEN_LEFT_GUTTER_PX)

/**
 * Converts Window Controls Overlay geometry into the horizontal positions
 * consumed by AppLayout. macOS reports a zero-sized overlay after entering
 * fullscreen; that is a real state, not a reason to restore windowed
 * traffic-light fallbacks.
 */
export function resolveElectronTitlebarGeometry({
  rect,
  overlayVisible,
}: {
  rect: ElectronTitlebarRect | null
  overlayVisible?: boolean
}): ElectronTitlebarGeometry {
  const hasFiniteRect =
    rect != null &&
    Number.isFinite(rect.x) &&
    Number.isFinite(rect.y) &&
    Number.isFinite(rect.width) &&
    Number.isFinite(rect.height)

  if (
    overlayVisible === false ||
    (hasFiniteRect && rect != null && (rect.width <= 0 || rect.height <= 0))
  ) {
    return FULLSCREEN_GEOMETRY
  }

  const trafficLightAreaX =
    hasFiniteRect && rect != null && rect.x > 0
      ? Math.round(rect.x)
      : WINDOWED_TRAFFIC_LIGHT_AREA_X_FALLBACK_PX

  return geometryFromToggleLeft(true, trafficLightAreaX + TITLEBAR_TOGGLE_GAP_PX)
}
