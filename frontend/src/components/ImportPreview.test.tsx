// @vitest-environment jsdom
// ייבוא אקסל, שלב 2 (011): שמירה, קובץ שכבר נקלט, פענוח ברקע.
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { ImportPreview, POLL_MS, type ImportView } from './ImportPreview'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })

const row = (line: number, extra: object = {}) => ({ line, row: { 'ת"ז': String(line) }, ...extra })

const VIEW: ImportView = {
  import_id: 5, title: 'בחנים', status: 'preview', processing: false, error: null, can_commit: true,
  ok: [row(2, { data: { name: 'שרה' } })], unknown: [row(3, { reason: 'ת"ז לא קיימת במערכת' })],
  duplicates: [], errors: [], already_imported: false, already_imported_at: null,
}

const renderPreview = (p: ImportView, onDone = vi.fn()) => {
  render(<ToastProvider><ImportPreview p={p} onDone={onDone} /></ToastProvider>)
  return onDone
}

const calls = (m: ReturnType<typeof vi.fn>) => m.mock.calls.map((c) => [String(c[0]).replace(/^.*\/api/, ''), c[1]?.method ?? 'GET'])

describe('ImportPreview', () => {
  it('שמירה שולחת commit ומחזירה את המונים', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ import_id: 5, saved: 1, queued: 1, duplicates: 0, errors: 0 }))
    vi.stubGlobal('fetch', fetchMock)
    const onDone = renderPreview(VIEW)
    expect(screen.getByText(T.imports.unknownNote, { exact: false })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: T.imports.save }))
    await waitFor(() => expect(onDone).toHaveBeenCalledWith(expect.objectContaining({ saved: 1, queued: 1 })))
    expect(calls(fetchMock)).toEqual([['/imports/5/commit', 'POST']])
  })

  it('ת"ז בשורות הקובץ מוסתרת (החלטה 156)', () => {
    renderPreview({ ...VIEW, unknown: [row(3, { row: { 'ת"ז': '123456782', 'פריט': 'בוחן' }, reason: 'לא קיימת' })] })
    expect(screen.getByText('*****6782 | בוחן')).toBeTruthy()
    expect(screen.queryByText(/123456782/)).toBeNull()
  })

  it('קובץ שכבר נקלט: אזהרה "הקובץ כבר נקלט" ואין כפתור שמירה', () => {
    renderPreview({ ...VIEW, can_commit: false, already_imported: true, already_imported_at: '2026-12-10T09:30:00' })
    expect(screen.getByRole('alert').textContent).toContain('הקובץ כבר נקלט')
    expect(screen.queryByRole('button', { name: T.imports.save })).toBeNull()
    expect(screen.queryByText(T.imports.previewOnly)).toBeNull()
  })

  it('ביטול שולח cancel לשרת', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)
    const onDone = renderPreview(VIEW)
    fireEvent.click(screen.getByRole('button', { name: T.imports.cancel }))
    await waitFor(() => expect(onDone).toHaveBeenCalled())
    expect(calls(fetchMock)).toEqual([['/imports/5/cancel', 'POST']])
  })

  it('קובץ גדול: מחכה לפענוח ברקע ואז מציג את התצוגה המקדימה', async () => {
    vi.useFakeTimers()
    const fetchMock = vi.fn().mockResolvedValue(json(VIEW))
    vi.stubGlobal('fetch', fetchMock)
    renderPreview({ ...VIEW, processing: true, can_commit: false, ok: [], unknown: [] })
    expect(screen.getByRole('status').textContent).toBe(T.imports.processing)
    expect(screen.queryByRole('button', { name: T.imports.save })).toBeNull()
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS) })
    expect(calls(fetchMock)).toEqual([['/imports/5', 'GET']])
    expect(screen.getByRole('button', { name: T.imports.save })).toBeTruthy()
  })

  it('פענוח ברקע שנכשל מציג את השגיאה', () => {
    renderPreview({ ...VIEW, status: 'cancelled', can_commit: false, error: 'חסרות עמודות בקובץ: תאריך' })
    expect(screen.getByRole('alert').textContent).toBe('חסרות עמודות בקובץ: תאריך')
  })
})
