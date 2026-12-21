// @vitest-environment jsdom
// רכיבי V6 של אזור הצוות: פס תהליך, מלבן עם לשוניות ועימוד, כרטיסי בית, מקרא ולוח נקודות
import { cleanup, fireEvent, render, renderHook, screen, act } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOT_COLORS, DotsLegend, MonthDots, StaffHomeCards, StaffPager, StaffPanel, StaffPipeline, usePaged } from './StaffUI'

afterEach(cleanup)

describe('StaffUI V6', () => {
  it('StaffPipeline: שלב פעיל מסומן ו-onStep נקרא', () => {
    const onStep = vi.fn()
    render(<StaffPipeline steps={[{ key: 'a', label: 'הוגשו', count: 2 }, { key: 'b', label: 'ממתינות', count: 8 }]} active="b" onStep={onStep} />)
    expect(screen.getByText('ממתינות').closest('li')?.getAttribute('aria-current')).toBe('step')
    fireEvent.click(screen.getByRole('button', { name: /הוגשו/ }))
    expect(onStep).toHaveBeenCalledWith('a')
  })

  it('usePaged: 8 לעמוד כברירת מחדל, ואיפוס לעמוד 1 כשמפתח הלשונית משתנה', () => {
    const items = Array.from({ length: 20 }, (_, i) => i)
    const { result, rerender } = renderHook(({ k }) => usePaged(items, undefined, k), { initialProps: { k: 'x' } })
    expect(result.current.pageItems).toHaveLength(8)
    act(() => result.current.pager.onPage(3))
    expect(result.current.pageItems).toEqual([16, 17, 18, 19])
    rerender({ k: 'y' })
    expect(result.current.page).toBe(1)
  })

  it('StaffPager: מידע, ניווט, ולא מוצג כשהכול בעמוד אחד', () => {
    const onPage = vi.fn()
    const { container, rerender } = render(<StaffPager page={1} total={20} onPage={onPage} />)
    expect(screen.getByText('מציג 1–8 מתוך 20')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'לעמוד הבא' }))
    expect(onPage).toHaveBeenCalledWith(2)
    expect((screen.getByRole('button', { name: 'לעמוד הקודם' }) as HTMLButtonElement).disabled).toBe(true)
    rerender(<StaffPager page={1} total={5} onPage={onPage} />)
    expect(container.querySelector('.st-pager')).toBeNull()
  })

  it('StaffPanel: לשוניות עם מספרים, פעילה מסומנת, חצים מחליפים לשונית, ועימוד מובנה', () => {
    function Demo() {
      const [t, setT] = useState('a')
      const p = usePaged(Array.from({ length: 10 }, (_, i) => i), undefined, t)
      return (
        <StaffPanel tabs={[{ key: 'a', label: 'מחכות', count: 8 }, { key: 'b', label: 'דחופות', count: 1, hot: true }]} activeTab={t} onTab={setT} pager={p.pager}>
          {p.pageItems.map((i) => <div key={i} className="item-x">{i}</div>)}
        </StaffPanel>
      )
    }
    const { container } = render(<Demo />)
    expect(screen.getByRole('tab', { name: /מחכות/ }).getAttribute('aria-selected')).toBe('true')
    expect(container.querySelectorAll('.item-x')).toHaveLength(8)
    fireEvent.keyDown(screen.getByRole('tab', { name: /מחכות/ }), { key: 'ArrowDown' })
    expect(screen.getByRole('tab', { name: /דחופות/ }).getAttribute('aria-selected')).toBe('true')
    expect(container.querySelector('.st-ptab-hot')?.textContent).toBe('1')
  })

  it('StaffHomeCards: שלושה כרטיסים עם מספר וקישור', () => {
    render(<MemoryRouter><StaffHomeCards cards={[{ key: 'r', label: 'בקשות', value: 8, caption: 'מחכות', cta: 'לטפל', to: '/x', hot: true }]} /></MemoryRouter>)
    expect(screen.getByTestId('hcard-r').className).toContain('st-hcard-hot')
    expect(screen.getByRole('link', { name: /לטפל/ }).getAttribute('href')).toBe('/x')
  })

  it('DotsLegend ו-MonthDots: צבעי הבעלים, ולחיצה על יום בוחרת אותו', () => {
    const onSelect = vi.fn()
    const { container } = render(<><DotsLegend defaultOpen /><MonthDots weekdays={['א׳']} selected="2027-01-02" onSelect={onSelect}
      days={[{ date: '2027-01-02', num: 'ג׳', name: 'ג׳ טבת', dots: ['exam', 'submission'] }]} /></>)
    expect(DOT_COLORS.exam).toBe('#1F5F4A')
    expect(DOT_COLORS.submission).toBe('#8A6D00')
    expect(DOT_COLORS.activity).toBe('#4F7A28')
    expect(container.querySelectorAll('.st-legend li')).toHaveLength(Object.keys(DOT_COLORS).length)
    const cell = screen.getByRole('button', { name: /ג׳ טבת/ })
    expect(cell.closest('.st-md')!.querySelectorAll('.st-ldot')).toHaveLength(2)
    fireEvent.click(cell)
    expect(onSelect).toHaveBeenCalledWith('2027-01-02')
  })
})
