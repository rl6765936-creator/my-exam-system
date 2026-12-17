// @vitest-environment jsdom
// בקשות ממתינות (013): קבוצות לפי סוג עם מונה, הדחופות ראשונות.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { ToastProvider } from '../ui'
import { ActionList, type ActionGroup } from './CoordinatorHome'

afterEach(cleanup)

const item = (type: string, id: number, urgent = false) => ({
  type, id, title: `${type}-${id}`, urgent, actions: [], data: {}, created_at: '2026-12-01T08:00:00',
})

// ספק דוגמה ("sample") לצד ספק אמיתי – כפי שהשרת מחזיר: הקבוצה עם הדחופה ראשונה
const GROUPS: ActionGroup[] = [
  { type: 'sample', label: 'בקשת דוגמה', order: 8, count: 2, urgent_count: 1, items: [item('sample', 2, true), item('sample', 1)] },
  { type: 'approval', label: 'אישור התנגשות', order: 0, count: 1, urgent_count: 0, items: [item('approval', 5)] },
]

function renderList(groups: ActionGroup[], sort = 'urgency') {
  return render(
    <ToastProvider>
      <MemoryRouter>
        <ActionList groups={groups} sort={sort} reload={() => {}} />
      </MemoryRouter>
    </ToastProvider>,
  )
}

const order = (c: HTMLElement) => Array.from(c.querySelectorAll('.action-group')).map((g) => g.getAttribute('data-type'))

describe('בקשות ממתינות', () => {
  it('מציג קבוצה לכל סוג עם מונה ותגית דחופות, לפי הסדר מהשרת (דחופות ראשונות)', () => {
    const { container } = renderList(GROUPS)
    expect(order(container)).toEqual(['sample', 'approval'])
    const first = container.querySelector('.action-group')!
    expect(first.textContent).toContain('בקשת דוגמה')
    expect(first.querySelector('.tag.ink')?.textContent).toBe('2')
    expect(first.querySelector('.tag.hot')?.textContent).toBe('דחופה אחת')
    const titles = Array.from(first.querySelectorAll('.item')).map((e) => e.textContent)
    expect(titles[0]).toContain('sample-2')
  })

  it('במיון "לפי סוג" הקבוצות בסדר הרישום של הספקים', () => {
    const { container } = renderList(GROUPS, 'type')
    expect(order(container)).toEqual(['approval', 'sample'])
  })

  it('סינון לפי סוג משאיר קבוצה אחת', () => {
    const { container } = renderList(GROUPS)
    fireEvent.click(screen.getByRole('button', { name: /בקשת דוגמה/ }))
    expect(order(container)).toEqual(['sample'])
  })

  it('עד 10 פריטים, ואז "הצג הכול"', () => {
    const many: ActionGroup[] = [{ type: 'sample', label: 'בקשת דוגמה', order: 8, count: 12, urgent_count: 0,
      items: Array.from({ length: 12 }, (_, i) => item('sample', i + 1)) }]
    const { container } = renderList(many)
    expect(container.querySelectorAll('.item').length).toBe(10)
    fireEvent.click(screen.getByRole('button', { name: 'הצג הכול (12)' }))
    expect(container.querySelectorAll('.item').length).toBe(12)
  })

  it('דחופות מכל הקבוצות מוצגות תמיד, והמגבלה חלה רק על השאר', () => {
    const groups: ActionGroup[] = [
      { type: 'sample', label: 'בקשת דוגמה', order: 8, count: 16, urgent_count: 1,
        items: [item('sample', 100, true), ...Array.from({ length: 15 }, (_, i) => item('sample', i + 1))] },
      { type: 'approval', label: 'אישור התנגשות', order: 0, count: 3, urgent_count: 3,
        items: [item('approval', 1, true), item('approval', 2, true), item('approval', 3, true)] },
    ]
    const { container } = renderList(groups)
    const ids = (type: string) => Array.from(container.querySelectorAll(`.action-group[data-type="${type}"] .item-title`)).map((e) => e.textContent)
    expect(ids('approval')).toEqual(['approval-1', 'approval-2', 'approval-3'])
    // הדחופה של הקבוצה הראשונה ועוד 10 רגילות, בסדר שהגיע מהשרת
    expect(ids('sample')).toEqual(['sample-100', ...Array.from({ length: 10 }, (_, i) => `sample-${i + 1}`)])
    fireEvent.click(screen.getByRole('button', { name: 'הצג הכול (19)' }))
    expect(container.querySelectorAll('.item').length).toBe(19)
  })

  it('בלי בקשות – הודעה ריקה', () => {
    renderList([])
    expect(screen.getByText('אין כרגע משימות שמחכות לך')).toBeTruthy()
  })
})
