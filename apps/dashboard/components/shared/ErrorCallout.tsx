'use client'
import { ErrorState } from '../ui/ErrorState'

interface Props {
  message: string
}

export function ErrorCallout({ message }: Props) {
  return <ErrorState message={message} />
}
