// @vitest-environment jsdom
// רכיבי העיצוב המשותפים של אזור הצוות (STAFF-foundation)
import { cleanup, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { Chip, DefList, Dot, StaffEmpty, StaffHead, StatTiles } from './StaffUI'

afterEach(cleanup)

describe('StaffUI', () => {
  it('Chip ו-Dot מחילים את הכיתה לפי הגוון', () => {
    const { container } = render(<><Chip>רגיל</Chip><Chip tone="red">דחוף</Chip><Dot tone="green" label="אושרה" /><Dot /></>)
    expect(screen.getByText('רגיל').className).toBe('st-chip')
    expect(screen.getByText('דחוף').className).toBe('st-chip st-chip-red')
    expect(screen.getByRole('img', { name: 'אושרה' }).className).toBe('st-dot st-dot-green')
    expect(container.querySelector('.st-dot[aria-hidden="true"]')).toBeTruthy()
  })

  it('StatTiles: מספר, כיתוב ופס עם רוחב וצבע, וקישור כשיש to', () => {
    const { container } = render(
      <MemoryRouter><StatTiles tiles={[{ key: 'a', value: 3, label: 'ממתינות', pct: 30, color: 'red' }, { key: 'b', value: 1, label: 'קישור', pct: 250, to: '/x' }]} /></MemoryRouter>,
    )
    expect(screen.getByTestId('tile-a').textContent).toContain('3')
    const bar = container.querySelector('.st-tile-bar') as HTMLElement
    expect(bar.style.getPropertyValue('--w')).toBe('30%')
    expect(bar.style.getPropertyValue('--c')).toBe('red')
    expect(screen.getByTestId('tile-b').getAttribute('href')).toBe('/x')
    expect((container.querySelectorAll('.st-tile-bar')[1] as HTMLElement).style.getPropertyValue('--w')).toBe('100%')
  })

  it('DefList מדלגת על שורה בלי ערך, ו-StaffHead/StaffEmpty מציגים כותרת', () => {
    const { container } = render(<><DefList rows={[['מבחן', 'חשבון'], ['הערה', ''], ['עילה', null]]} /><StaffHead title="כותרת" sub="משנה" /><StaffEmpty title="ריק">הסבר</StaffEmpty></>)
    expect(container.querySelectorAll('dt')).toHaveLength(1)
    expect(screen.getByRole('heading', { name: 'כותרת' })).toBeTruthy()
    expect(screen.getByRole('status').textContent).toContain('הסבר')
  })
})
