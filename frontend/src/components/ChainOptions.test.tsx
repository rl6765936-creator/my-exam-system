// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ChainOption } from '../chain'
import ChainOptions, { ChainSummary } from './ChainOptions'

afterEach(cleanup)

const option: ChainOption = {
  steps: [
    { event_id: 1, title: 'דידקטיקה', from: '2027-03-01', to: '2027-03-03', coordinator: 'מרים', students: 11 },
    { event_id: 2, title: 'מבני נתונים', from: '2027-03-03', to: '2027-03-04', coordinator: 'חנה', students: 19 },
  ],
  kodesh_makeups: [{ event_id: 9, title: 'השקפה', date: '2027-03-03', coordinator: 'פסי', students: 4, can_return: true }],
  exams: 2, coordinators: ['חנה', 'מרים', 'פסי'], approvers: ['חנה', 'פסי'], students: 24,
}

describe('ChainOptions: תחזית ושליחה', () => {
  it('מציגה את המבחנים לפי הסדר, את התחזית ואת השלמת הקודש', () => {
    render(<ChainOptions chains={[option]} ceiling={3} canSend onSend={() => {}} />)
    expect(screen.getByText(/עד 3 מבחנים/)).toBeTruthy()
    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[0].textContent).toContain('דידקטיקה')
    expect(items[1].textContent).toContain('מבני נתונים')
    expect(screen.getByText(/2 מבחנים · 24 תלמידות · מאשרות: חנה, פסי/)).toBeTruthy()
    expect(screen.getByText(/4 תלמידות עם השקפה/)).toBeTruthy()
    expect(screen.getByText(/שום דבר לא זז עד שכל המרכזות/)).toBeTruthy()
  })

  it('שליחה מעבירה את השרשרת שנבחרה, וחסומה בלי סיבה', () => {
    const onSend = vi.fn()
    const { rerender } = render(<ChainOptions chains={[option]} canSend={false} onSend={onSend} />)
    const btn = screen.getByRole('button', { name: 'שליחת השרשרת לאישור' }) as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    rerender(<ChainOptions chains={[option]} canSend onSend={onSend} />)
    fireEvent.click(screen.getByRole('button', { name: 'שליחת השרשרת לאישור' }))
    expect(onSend).toHaveBeenCalledWith(option)
  })

  it('בלי שרשרת: ההסבר מהשרת, ובלי הסבר – כלום', () => {
    const { container, rerender } = render(<ChainOptions chains={[]} explanation="גוררת שינויים רבים מדי" canSend onSend={() => {}} />)
    expect(screen.getByTestId('chain-none').textContent).toBe('גוררת שינויים רבים מדי')
    rerender(<ChainOptions chains={[]} canSend onSend={() => {}} />)
    expect(container.textContent).toBe('')
  })
})

describe('ChainSummary: דף בקשת האישור', () => {
  it('הצעדים בסדר, עם מספר התלמידות והשלמת הקודש', () => {
    render(<ChainSummary chain={{ steps: option.steps, kodesh_makeups: option.kodesh_makeups }} />)
    expect(screen.getAllByRole('listitem').map((l) => l.textContent)).toEqual([
      expect.stringContaining('דידקטיקה'), expect.stringContaining('19 תלמידות'),
    ])
    expect(screen.getByText(/יעברו להשלמה של מבחן הקודש/)).toBeTruthy()
  })
})
