// @vitest-environment jsdom
// בוגרות (G1 #164): רשימה עם פרטי קשר, כפתור "קיבלה תעודה" רק כשממתינה ואין חובות, והרשאות המסך.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { canAccess } from '../access'
import type { Me } from '../auth'
import { T } from '../texts'
import { GraduatesTable, type GraduateRow } from './Graduates'

afterEach(cleanup)

const row = (over: Partial<GraduateRow> = {}): GraduateRow => ({
  id: 3, full_name: 'רחל לוי', national_id: '123456782', home_class: 'יב1', phone: '050-1234567', email: 'r@example.com',
  grad_status: 'no_cert', grad_status_label: 'ללא תעודה', remaining: 2, grad_since: '2026-07-01', stop_reminders: false, ...over,
})

const noop = () => {}

describe('רשימת הבוגרות', () => {
  it('מציגה טלפון ומייל, ות"ז מוסתרת', () => {
    render(<GraduatesTable rows={[row()]} onEdit={noop} onDebts={noop} onCert={noop} />)
    expect(screen.getByText('050-1234567')).toBeTruthy()
    expect(screen.getByText('r@example.com')).toBeTruthy()
    expect(screen.queryByText('123456782')).toBeNull()
  })

  it('"קיבלה תעודה" רק לבוגרת שממתינה לתעודה ואין לה חובות', () => {
    render(<GraduatesTable rows={[row()]} onEdit={noop} onDebts={noop} onCert={noop} />)
    expect(screen.queryByRole('button', { name: T.graduates.gotCert })).toBeNull()
    cleanup()
    const onCert = vi.fn()
    render(<GraduatesTable rows={[row({ grad_status: 'waiting_cert', remaining: 0 })]} onEdit={noop} onDebts={noop} onCert={onCert} />)
    fireEvent.click(screen.getByRole('button', { name: T.graduates.gotCert }))
    expect(onCert).toHaveBeenCalledWith(expect.objectContaining({ id: 3 }))
  })

  it('עריכה וחובות קוראות לפעולה עם הבוגרת', () => {
    const onEdit = vi.fn()
    const onDebts = vi.fn()
    render(<GraduatesTable rows={[row()]} onEdit={onEdit} onDebts={onDebts} onCert={noop} />)
    fireEvent.click(screen.getByRole('button', { name: T.graduates.edit }))
    fireEvent.click(screen.getByRole('button', { name: T.graduates.debts }))
    expect(onEdit).toHaveBeenCalledOnce()
    expect(onDebts).toHaveBeenCalledOnce()
  })

  it('רשימה ריקה', () => {
    render(<GraduatesTable rows={[]} onEdit={noop} onDebts={noop} onCert={noop} />)
    expect(screen.getByText(T.graduates.empty)).toBeTruthy()
  })
})

describe('הרשאות המסך', () => {
  const me = (r: string) => ({ roles: [r] }) as unknown as Me
  it('רק מזכירות', () => {
    expect(canAccess(me('secretary'), '/secretary/graduates')).toBe(true)
    expect(canAccess(me('coordinator'), '/secretary/graduates')).toBe(false)
    expect(canAccess(me('student'), '/secretary/graduates')).toBe(false)
  })
})
