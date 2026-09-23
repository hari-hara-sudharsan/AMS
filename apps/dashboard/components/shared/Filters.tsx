'use client'
import { Select, SelectItem, Flex } from '@tremor/react'
import { TIME_WINDOW_OPTIONS, type TimeWindow } from '@/lib/time'

interface Props {
  window: TimeWindow
  project: string
  feature: string
  projectOptions?: string[]
  featureOptions?: string[]
  onWindowChange: (w: TimeWindow) => void
  onProjectChange: (p: string) => void
  onFeatureChange: (f: string) => void
}

export function Filters({
  window,
  project,
  feature,
  projectOptions = [],
  featureOptions = [],
  onWindowChange,
  onProjectChange,
  onFeatureChange,
}: Props) {
  return (
    <Flex className="gap-3 flex-wrap">
      <Select
        value={window}
        onValueChange={(v) => onWindowChange(v as TimeWindow)}
        placeholder="Time window"
        className="min-w-[130px]"
      >
        {TIME_WINDOW_OPTIONS.map((opt) => (
          <SelectItem key={opt.value} value={opt.value}>
            {opt.label}
          </SelectItem>
        ))}
      </Select>

      <Select
        value={project}
        onValueChange={onProjectChange}
        placeholder="All Projects"
        className="min-w-[150px]"
      >
        <SelectItem value="">All Projects</SelectItem>
        {projectOptions.map((p) => (
          <SelectItem key={p} value={p}>{p}</SelectItem>
        ))}
      </Select>

      <Select
        value={feature}
        onValueChange={onFeatureChange}
        placeholder="All Features"
        className="min-w-[150px]"
      >
        <SelectItem value="">All Features</SelectItem>
        {featureOptions.map((f) => (
          <SelectItem key={f} value={f}>{f}</SelectItem>
        ))}
      </Select>
    </Flex>
  )
}
