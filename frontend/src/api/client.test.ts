import { describe, expect, it } from 'vitest'
import { formatApiError } from './client'

describe('formatApiError', () => {
  it('replaces HTML error pages with a short message', () => {
    const error = { statusCode: 400, data: '<!DOCTYPE html>\n<html lang="en"><body>Traceback…</body></html>' }
    expect(formatApiError(error)).toBe('Server error (HTTP 400). Details are in the server log.')
  })

  it('keeps plain-text and JSON detail messages', () => {
    expect(formatApiError({ statusCode: 400, data: 'Missing file.' })).toBe('Missing file.')
    expect(formatApiError({ statusCode: 400, data: { detail: 'Bad project.' } })).toBe('Bad project.')
  })
})
