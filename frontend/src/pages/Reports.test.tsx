// @vitest-environment jsdom
// דוח חובות ותיקות: אריחי מדדים מחושבים מהשורות, טבלה, ומצב ריק.
import { QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createQueryClient } from '../queryClient'
import { ToastProvider } from '../ui'
import { OldDebts } from './Reports'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const ROW = (id: number, student: string, subject: string, date: string) => ({
  id, student, home_class: 'שנה א', subject, event: 'מבחן', event_date: '2026-11-15', reason: 'נעדרה', date, status: 'פתוחה',
})

function mount(rows: unknown[]) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => ({
    ok: true, status: 200, headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => (String(url).includes('/basedata') ? { subjects: [], home_classes: [] } : { months: 3, rows }),
  })))
  render(<QueryClientProvider client={createQueryClient()}><ToastProvider><MemoryRouter><OldDebts /></MemoryRouter></ToastProvider></QueryClientProvider>)
}

describe('OldDebts', () => {
  it('מציג אריחי מדדים וטבלה', async () => {
    mount([ROW(1, 'רחל', 'אנגלית', '2026-10-01'), ROW(2, 'רחל', 'מחשבים', '2026-09-01'), ROW(3, 'לאה', 'אנגלית', '2026-08-01')])
    await waitFor(() => expect(screen.getByTestId('tile-total')).toBeTruthy())
    expect(within(screen.getByTestId('tile-total')).getByText('3')).toBeTruthy()
    expect(within(screen.getByTestId('tile-students')).getByText('2')).toBeTruthy()
    expect(within(screen.getByTestId('tile-subjects')).getByText('2')).toBeTruthy()
    expect(screen.getAllByText(/שנה א/)).toHaveLength(3)
  })

  it('בלי חובות: מצב ריק ואפס באריחים', async () => {
    mount([])
    await waitFor(() => expect(screen.getByTestId('tile-total')).toBeTruthy())
    expect(within(screen.getByTestId('tile-total')).getByText('0')).toBeTruthy()
    expect(screen.getByText('הכול מטופל')).toBeTruthy()
    expect(screen.queryByText(/שנה א/)).toBeNull()
  })
})
