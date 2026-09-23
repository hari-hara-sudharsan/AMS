// Skeleton building blocks — animate-pulse shimmer per block/API area

export function SkeletonCard({ height = 'h-32' }: { height?: string }) {
  return (
    <div className={`rounded-tremor-default border border-tremor-border bg-tremor-background p-6 animate-pulse ${height}`}>
      <div className="h-4 w-1/3 bg-gray-200 rounded mb-3" />
      <div className="h-8 w-1/2 bg-gray-300 rounded mb-2" />
      <div className="h-3 w-1/4 bg-gray-200 rounded" />
    </div>
  )
}

export function SkeletonKpiValue({ wide = false }: { wide?: boolean }) {
  return (
    <div className="animate-pulse mt-0.5">
      <div className={`h-7 ${wide ? 'w-28' : 'w-20'} bg-slate-200 rounded mb-1.5`} />
      <div className="h-3 w-32 bg-slate-100 rounded" />
    </div>
  )
}

export function SkeletonChart({ height = 'h-44' }: { height?: string }) {
  const bars = [55, 75, 60, 85, 70, 90, 65, 80, 95, 72, 85, 78]
  return (
    <div className={`animate-pulse ${height} flex flex-col`}>
      <div className="flex items-end gap-1 flex-1 pb-1">
        {bars.map((h, i) => (
          <div key={i} className="flex-1 bg-slate-100 rounded-t" style={{ height: `${h}%` }} />
        ))}
      </div>
      <div className="flex gap-1 pt-1">
        {bars.map((_, i) => (
          <div key={i} className="flex-1 h-2 bg-slate-100 rounded" />
        ))}
      </div>
    </div>
  )
}

export function SkeletonTableRows({ cols = 4, rows = 5 }: { cols?: number; rows?: number }) {
  const widths = ['w-24', 'w-16', 'w-16', 'w-12', 'w-14']
  return (
    <>
      {Array.from({ length: rows }).map((_, i) => (
        <tr key={i} className="border-b border-slate-50">
          {Array.from({ length: cols }).map((_, j) => (
            <td key={j} className="px-4 py-2.5">
              <div className={`animate-pulse bg-slate-100 rounded h-3 ${widths[j % widths.length]} ${j > 0 ? 'ml-auto' : ''}`} />
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

export function SkeletonActionItem() {
  return (
    <div className="animate-pulse flex items-start gap-3 p-3 rounded-xl border border-slate-100">
      <div className="w-6 h-6 rounded-full bg-slate-200 flex-shrink-0 mt-0.5" />
      <div className="flex-1 space-y-2">
        <div className="flex gap-2 items-center">
          <div className="h-4 w-20 bg-slate-200 rounded" />
          <div className="h-4 w-14 bg-slate-100 rounded" />
        </div>
        <div className="h-3 w-48 bg-slate-200 rounded" />
        <div className="h-3 w-28 bg-slate-100 rounded" />
      </div>
      <div className="w-14 h-5 bg-slate-200 rounded flex-shrink-0" />
    </div>
  )
}

export function SkeletonStatRow() {
  return (
    <div className="animate-pulse flex items-center gap-3">
      <div className="h-3 w-24 bg-slate-200 rounded flex-shrink-0" />
      <div className="flex-1 h-2 bg-slate-100 rounded-full" />
      <div className="h-3 w-12 bg-slate-200 rounded flex-shrink-0" />
    </div>
  )
}

export function SkeletonMetricTile() {
  return (
    <div className="animate-pulse flex-1 min-w-20 rounded-xl p-3 border border-slate-100 bg-slate-50 text-center">
      <div className="h-3 w-8 bg-slate-200 rounded mx-auto mb-2" />
      <div className="h-6 w-16 bg-slate-200 rounded mx-auto mb-1" />
      <div className="h-2 w-10 bg-slate-100 rounded mx-auto" />
    </div>
  )
}
