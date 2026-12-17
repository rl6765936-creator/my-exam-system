// ת"ז מוצגת במסכים מוסתרת חלקית: *****1234 (אפיון טכנולוגי §3.3, משימה 107).
import { describe, expect, it } from 'vitest'
import { maskNationalId, maskRawCell } from './nationalId'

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

describe('תא משורת אקסל', () => {
  it('עמודת ת"ז מוסתרת, שאר העמודות כמו שהן', () => {
    expect(maskRawCell('ת"ז', '000000018')).toBe('*****0018')
    expect(maskRawCell('תעודת זהות', 123456782)).toBe('*****6782')
    expect(maskRawCell('שם', 'שרה')).toBe('שרה')
    expect(maskRawCell('פריט', null)).toBe('')
  })
})
