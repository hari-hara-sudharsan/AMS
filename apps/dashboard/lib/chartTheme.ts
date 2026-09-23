/** Shared chart palette and Recharts-friendly tokens — keep semantic, restrained. */

export const CHART_PALETTE = [
  '#4f46e5', // accent-500
  '#0d9488', // teal
  '#d97706', // warning-600
  '#dc2626', // danger-600
  '#6366f1',
  '#52525f', // graphite-600
  '#15803d', // success-700
  '#8e8e9d', // graphite-400
] as const

export const CHART_GRID_STROKE = 'rgba(26, 26, 32, 0.06)'
export const CHART_AXIS_FILL = '#8e8e9d'
export const CHART_AXIS_FONT_SIZE = 11

export const chartMargin = { top: 8, right: 12, left: 0, bottom: 0 }

export const rechartsCartesianGrid = {
  stroke: CHART_GRID_STROKE,
  strokeDasharray: '3 3',
  vertical: false,
}

export const rechartsXAxis = {
  tick: { fill: CHART_AXIS_FILL, fontSize: CHART_AXIS_FONT_SIZE },
  axisLine: false as const,
  tickLine: false as const,
}

export const rechartsYAxis = {
  tick: { fill: CHART_AXIS_FILL, fontSize: CHART_AXIS_FONT_SIZE },
  axisLine: false as const,
  tickLine: false as const,
  width: 48,
}
