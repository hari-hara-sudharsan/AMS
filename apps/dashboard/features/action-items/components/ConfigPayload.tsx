'use client'
import { Callout } from '@tremor/react'

interface Props {
  payload: Record<string, unknown>
}

export function ConfigPayload({ payload }: Props) {
  return (
    <Callout color="slate" title="Applied LiteLLM config change">
      <code className="block font-mono text-xs overflow-x-auto whitespace-pre-wrap">
        {JSON.stringify(payload, null, 2)}
      </code>
    </Callout>
  )
}
