import { describe, expect, it } from 'vitest'
import { approvalEmailValue, statusTag, voteText } from './Approvals'

describe('בקשות אישור (E4)', () => {
  it('צבע הסטטוס: דחופה בולטת, אושרה ירוקה', () => {
    expect(statusTag({ status: 'pending', urgent: true })).toBe('tag bad')
    expect(statusTag({ status: 'pending', urgent: false })).toBe('tag mark')
    expect(statusTag({ status: 'approved', urgent: false })).toBe('tag ok')
    expect(statusTag({ status: 'expired', urgent: true })).toBe('tag')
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
