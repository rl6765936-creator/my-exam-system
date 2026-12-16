// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import indexHtml from '../../index.html?raw'
import HealthStatus from './HealthStatus'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('HealthStatus', () => {
  it('מציג "השרת פעיל" כש-/health מחזיר ok', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'ok' }) })
    vi.stubGlobal('fetch', fetchMock)
    render(<HealthStatus />)
    expect(await screen.findByText('השרת פעיל')).toBeTruthy()
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/health$/)
  })

  it('מציג "אין חיבור לשרת" כשהשרת לא עונה', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('network')))
    render(<HealthStatus />)
    expect(await screen.findByText('אין חיבור לשרת')).toBeTruthy()
  })

  it('מציג "אין חיבור לשרת" כשהשרת מחזיר שגיאה', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, json: async () => ({}) }))
    render(<HealthStatus />)
    expect(await screen.findByText('אין חיבור לשרת')).toBeTruthy()
  })
})

describe('index.html', () => {
  it('הממשק בעברית ומימין לשמאל כברירת מחדל', () => {
    const html: string = indexHtml
    expect(html).toMatch(/<html[^>]*lang="he"/)
    expect(html).toMatch(/<html[^>]*dir="rtl"/)
  })
})
