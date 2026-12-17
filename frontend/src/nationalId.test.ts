// ת"ז מוצגת במסכים מוסתרת חלקית: *****1234 (אפיון טכנולוגי §3.3, משימה 107).
import { describe, expect, it } from 'vitest'
import { maskNationalId } from './nationalId'

describe('הסתרת ת"ז', () => {
  it('מציגה רק את ארבע הספרות האחרונות', () => {
    expect(maskNationalId('123456782')).toBe('*****6782')
  })
  it('ת"ז קצרה (בלי אפסים מובילים) מוצגת באותו אורך', () => {
    expect(maskNationalId('18')).toBe('*****0018')
  })
  it('ערך ריק נשאר ריק', () => {
    expect(maskNationalId(null)).toBe('')
    expect(maskNationalId('')).toBe('')
  })
})
