// @vitest-environment jsdom
// קליטת תלמידות (U12, #453): התצוגה המקדימה מראה כמה חדשות, כמה יעודכנו, מה משתנה והשפעה על מבחנים.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { ToastProvider } from '../ui'
import { ImportPreview, type ImportView } from './ImportPreview'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const R = T.imports.roster
const ok = (line: number, data: object) => ({ line, row: { 'ת"ז': '123456782' }, data: { student: `תלמידה ${line}`, home_class: 'א1', changes: [], impact: null, ...data } })

const VIEW: ImportView = {
  import_id: 9, kind: 'student_roster', title: 'קליטת תלמידות', status: 'preview', processing: false, error: null, can_commit: true,
  ok: [
    ok(2, { action: 'new' }),
    ok(3, { action: 'new' }),
    ok(4, { action: 'update', changes: ['home_class', 'specializations'], impact: { events_added: 2, events_removed: 1, clashes: 0 } }),
    ok(5, { action: 'same' }),
  ],
  unknown: [], duplicates: [],
  errors: [{ line: 6, row: { 'ת"ז': '123' }, reason: 'ת"ז לא תקינה (ספרת הביקורת לא מתאימה)' }],
  already_imported: false, already_imported_at: null,
}

const renderPreview = (p: ImportView, onDone = vi.fn()) => {
  render(<ToastProvider><ImportPreview p={p} onDone={onDone} /></ToastProvider>)
  return onDone
}

describe('StudentRosterSummary', () => {
  it('מונה חדשות, מעודכנות וללא שינוי', () => {
    renderPreview(VIEW)
    const s = screen.getByTestId('roster-summary')
    expect(s.textContent).toContain(`${R.added} 2`)
    expect(s.textContent).toContain(`${R.updated} 1`)
    expect(s.textContent).toContain(`${R.unchanged} 1`)
    expect(s.textContent).toContain(R.errorsNote)
  })

  it('מה משתנה בתלמידה קיימת וההשפעה על מבחנים עתידיים', () => {
    renderPreview(VIEW)
    const row = within(screen.getByTestId('roster-summary')).getByText('תלמידה 4').closest('tr')!
    expect(row.textContent).toContain('כיתת אם, התמחויות')
    expect(row.textContent).toContain(R.impact({ events_added: 2, events_removed: 1, clashes: 0 }))
    expect(R.impact({ events_added: 2, events_removed: 1, clashes: 0 })).toBe('תיכנס ל-2 מבחנים · תצא מ-1 מבחנים')
  })

  it('שורת שגיאה מוצגת עם הסיבה, והת"ז מוסתרת', () => {
    renderPreview(VIEW)
    expect(screen.getByText('ת"ז לא תקינה (ספרת הביקורת לא מתאימה)')).toBeTruthy()
    expect(screen.queryByText(/123456782/)).toBeNull()
  })

  it('לא מוצג בסוגי ייבוא אחרים', () => {
    renderPreview({ ...VIEW, kind: 'quiz' })
    expect(screen.queryByTestId('roster-summary')).toBeNull()
  })

  it('שמירה שולחת commit', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ import_id: 9, saved: 3, queued: 0, duplicates: 0, errors: 1, report: { added: 2, updated: 1, unchanged: 1 } }), { status: 200, headers: { 'content-type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const onDone = renderPreview(VIEW)
    fireEvent.click(screen.getByRole('button', { name: T.imports.save }))
    await waitFor(() => expect(onDone).toHaveBeenCalledWith(expect.objectContaining({ report: { added: 2, updated: 1, unchanged: 1 } })))
  })
})
