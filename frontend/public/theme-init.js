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
