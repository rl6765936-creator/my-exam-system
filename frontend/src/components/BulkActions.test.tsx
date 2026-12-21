// @vitest-environment jsdom
// U9 (#448): הרכיב המשותף לפעולות על הרבה פריטים – בחירה, פס פעולות, שליחה במנות וסיכום.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { T } from '../texts'
import { BULK_LIMIT, BulkBar, BulkSummary, SelectAllBox, SelectBox, runBulk, useSelection } from './BulkActions'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } })
const B = T.bulk
const ALL = [{ id: 1, name: 'רחל' }, { id: 2, name: 'לאה' }, { id: 3, name: 'שרה' }]

function List() {
  const [q, setQ] = useState('')
  const rows = ALL.filter((r) => r.name.includes(q))
  const ids = rows.map((r) => r.id)
  const sel = useSelection(ids)
  return (
    <div>
      <input aria-label="סינון" value={q} onChange={(e) => setQ(e.target.value)} />
      <SelectAllBox sel={sel} ids={ids} />
      {rows.map((r) => <SelectBox key={r.id} sel={sel} id={r.id} name={r.name} />)}
      <BulkBar sel={sel} matching={ids}><button>פעולה</button></BulkBar>
      <output data-testid="sel">{sel.ids.join(',')}</output>
    </div>
  )
}

describe('בחירה ופס פעולות', () => {
  it('הפס מופיע רק כשנבחר משהו, עם "נבחרו N" וניקוי', () => {
    render(<List />)
    expect(screen.queryByRole('region', { name: B.bar })).toBeNull()
    fireEvent.click(screen.getByLabelText(B.select('רחל')))
    fireEvent.click(screen.getByLabelText(B.select('לאה')))
    expect(screen.getByText(B.selected(2))).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: B.selectAllMatching(3) }))
    expect(screen.getByTestId('sel').textContent).toBe('1,2,3')
    expect(screen.queryByRole('button', { name: B.selectAllMatching(3) })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: B.clear }))
    expect(screen.queryByRole('region', { name: B.bar })).toBeNull()
  })

  it('בחירת הכול מסמנת רק את מה שמתאים לסינון, ומה שיצא מהסינון לא נחשב נבחר', () => {
    render(<List />)
    fireEvent.click(screen.getByLabelText(B.selectAll))
    expect(screen.getByTestId('sel').textContent).toBe('1,2,3')
    fireEvent.change(screen.getByLabelText('סינון'), { target: { value: 'רחל' } })
    expect(screen.getByTestId('sel').textContent).toBe('1')
    expect(screen.getByText(B.selected(1))).toBeTruthy()
  })
})

describe('שליחה וסיכום', () => {
  it('שולחת במנות של 200 ומאחדת את הסיכום', async () => {
    const fetchMock = vi.fn(async (_u: string, init?: RequestInit) => {
      const ids: number[] = JSON.parse(String(init?.body)).ids
      return json({ done: ids.length - 1, failed: 1, results: ids.map((id, i) => ({ id, ok: i > 0, reason: i ? null : 'סיבה' })) })
    })
    vi.stubGlobal('fetch', fetchMock)
    const ids = Array.from({ length: BULK_LIMIT + 5 }, (_, i) => i + 1)
    const res = await runBulk('/postpone/bulk-decide', ids, { approve: true })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({ approve: true, ids: ids.slice(BULK_LIMIT) })
    expect(res.done).toBe(BULK_LIMIT + 3)
    expect(res.failed).toBe(2)
    expect(res.results).toHaveLength(BULK_LIMIT + 5)
  })

  it('הסיכום: "10 אושרו, 2 לא אושרו" והסיבה לכל אחת שנכשלה', () => {
    const results = [{ id: 1, ok: true, reason: null }, { id: 2, ok: false, reason: 'כבר טופלה' }, { id: 9, ok: false, reason: 'לא נמצא' }]
    render(<BulkSummary summary={{ done: 10, failed: 2, results }} line={B.approved} names={{ 1: 'רחל', 2: 'לאה' }} onClose={() => {}} />)
    expect(screen.getByText(B.approved(10, 2))).toBeTruthy()
    expect(screen.getByText('לאה').parentElement?.textContent).toBe('לאה: כבר טופלה')
    expect(screen.getByText(B.unknown(9))).toBeTruthy()
    expect(screen.queryByText('רחל')).toBeNull()
  })
})
