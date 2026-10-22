// Match next-themes' existing storage key/default before Vite and telemetry load.
// next-themes owns subsequent changes, storage events and OS preference updates.
(() => {
  let preference = 'system'
  try {
    preference = localStorage.getItem('theme') || 'system'
  } catch {
    // OS preference still works when browser storage is unavailable.
  }
  const dark = preference === 'dark' ||
    (preference !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
  document.documentElement.classList.toggle('light', !dark)
  document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
})()

// Apply typography before the first paint; React owns subsequent updates.
;(() => {
  try {
    const value = JSON.parse(localStorage.getItem('vestry-typography') || '{}')
    document.documentElement.dataset.font = value?.font === 'rounded' ? 'rounded' : 'inter'
    const savedWeight = value?.weight === '50' ? '15' : value?.weight === '100' ? '30' : value?.weight
    const weight = ['-100', '0', '15', '30'].includes(savedWeight) ? savedWeight : '0'
    document.documentElement.style.setProperty('--vestry-font-weight-offset', weight)
  } catch {
    // CSS defaults preserve the original appearance without storage.
  }
})()
