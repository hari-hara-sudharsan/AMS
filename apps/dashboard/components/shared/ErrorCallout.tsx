'use client'
import { Callout } from '@tremor/react'

interface Props {
  message: string
}

export function ErrorCallout({ message }: Props) {
  return (
    <Callout color="red" title="Error">
      {message}
    </Callout>
  )
}
