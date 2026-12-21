import { describe, expect, it } from 'vitest'
import { approvalEmailValue, statusTone, voteText } from './Approvals'

describe('בקשות אישור (E4)', () => {
  it('גוון הסטטוס: דחופה אדומה, אושרה ירוקה, ממתינה צהובה', () => {
    expect(statusTone({ status: 'pending', urgent: true })).toBe('red')
    expect(statusTone({ status: 'pending', urgent: false })).toBe('yellow')
    expect(statusTone({ status: 'approved', urgent: false })).toBe('green')
    expect(statusTone({ status: 'expired', urgent: true })).toBe('gray')
  })

  it('הקול של כל מאשרת בעברית', () => {
    expect(voteText({ decision: 'approved' })).toBe('אישרה')
    expect(voteText({ decision: 'rejected' })).toBe('דחתה')
    expect(voteText({ decision: null })).toBe('ממתינה')
  })

  it('ט18: "now" מאב הטיפוס ו-"immediate" – מיד; בלי בחירה – רק בסיכום היומי', () => {
    expect(approvalEmailValue('immediate')).toBe('immediate')
    expect(approvalEmailValue('now')).toBe('immediate')
    expect(approvalEmailValue('digest')).toBe('digest')
    expect(approvalEmailValue(undefined)).toBe('digest')
  })
})
