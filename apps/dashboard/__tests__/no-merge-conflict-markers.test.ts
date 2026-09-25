import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const AUTH_PATHS = [
  'app/api/auth/login/route.ts',
  'app/login/page.tsx',
  'middleware.ts',
  'lib/auth/sampleUser.ts',
  'lib/auth/session.ts',
  'lib/auth/loginNextPath.ts',
  'lib/auth/parseLoginRequest.ts',
]

const MARKER = /^(<<<<<<<|=======|>>>>>>>)/m

describe('auth sources have no git merge conflict markers', () => {
  for (const rel of AUTH_PATHS) {
    it(rel, () => {
      const text = readFileSync(join(__dirname, '..', rel), 'utf8')
      expect(text).not.toMatch(MARKER)
    })
  }
})
