/** Shared settings panel typography and controls — use with existing AMS tokens. */

export const settingsSectionClass = 'space-y-6'
export const settingsGroupClass = 'rounded-2xl border border-graphite-200/70 bg-white/90 p-5 md:p-6 shadow-ams-sm space-y-4'
export const settingsLabelClass = 'block text-caption font-semibold text-graphite-600 mb-1.5'
export const settingsHintClass = 'text-caption text-graphite-500 leading-relaxed'
export const settingsInputClass = 'ams-input !py-2.5 !px-3 text-sm max-w-md'
export const settingsRowClass = 'flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 py-3 border-b border-graphite-100/90 last:border-0'

export const toggleTrack = (on: boolean) =>
  [
    'relative inline-flex h-6 w-11 flex-shrink-0 items-center rounded-full transition-colors duration-200 ams-focus-ring',
    on ? 'bg-graphite-950' : 'bg-graphite-200',
  ].join(' ')

export const toggleThumb = (on: boolean) =>
  `inline-block h-4 w-4 transform rounded-full bg-white shadow-ams-sm transition-transform duration-200 ${on ? 'translate-x-6' : 'translate-x-1'}`
