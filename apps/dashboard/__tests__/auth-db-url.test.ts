import { afterEach, describe, expect, it } from 'vitest'
import { normalizeComposeAuthDatabaseUrl } from '@/lib/auth/db'

describe('normalizeComposeAuthDatabaseUrl', () => {
  afterEach(() => {
    delete process.env.AMS_COMPOSE_STACK
  })

  it('rewrites localhost to postgres inside compose', () => {
    process.env.AMS_COMPOSE_STACK = '1'
    const out = normalizeComposeAuthDatabaseUrl(
      'postgresql://aep:secret@localhost:5432/aep?sslmode=disable',
    )
    expect(out).toContain('@postgres:5432/')
    expect(out).not.toContain('@localhost')
  })

  it('leaves postgres hostname unchanged', () => {
    process.env.AMS_COMPOSE_STACK = '1'
    const url = 'postgresql://aep:secret@postgres:5432/aep?sslmode=disable'
    expect(normalizeComposeAuthDatabaseUrl(url)).toBe(url)
  })

  it('does not rewrite outside compose', () => {
    const url = 'postgresql://aep:secret@localhost:5432/aep?sslmode=disable'
    expect(normalizeComposeAuthDatabaseUrl(url)).toBe(url)
  })
})
