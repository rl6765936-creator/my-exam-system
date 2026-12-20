// @vitest-environment jsdom
// FIX80: תאריך עברי, ולידו הלועזי בקטן ובאפור.
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { DateInput, HDate, HPeriod } from './HDate'

afterEach(cleanup)

const greg = (c: HTMLElement) => c.querySelector('small.greg')?.textContent

describe('HDate', () => {
  it('קצר: עברי בלי שנה, והלועזי הקצר ב-small', () => {
    const { container } = render(<HDate d="2026-12-20" />)
    expect(container.textContent).toBe('י׳ טבת 20.12')
    expect(greg(container)).toBe('20.12')
  })
  it('ארוך: יום בשבוע ושנה עברית, והלועזי המלא', () => {
    const { container } = render(<HDate d="2026-12-20" long />)
    expect(container.textContent).toBe('יום ראשון, י׳ טבת תשפ״ז 20.12.26')
    expect(greg(container)).toBe('20.12.26')
  })
  it('חותמת זמן: עברי ושעה, והלועזי ב-small', () => {
    const { container } = render(<HDate at="2026-12-20T14:05:00" />)
    expect(container.textContent).toBe('י׳ טבת 14:05 20.12')
  })
  it('בלי תאריך לא מציג כלום', () => {
    expect(render(<HDate d={null} />).container.textContent).toBe('')
  })
  it('כותרת שבוע וחודש', () => {
    expect(render(<HPeriod from="2026-12-20" to="2026-12-26" />).container.textContent).toBe('י׳–ט״ז טבת 20.12–26.12')
    expect(render(<HPeriod from="2026-12-15" to="2026-12-15" month />).container.textContent).toBe('כסלו–טבת תשפ״ז דצמבר 2026')
  })
  it('שדה תאריך: התאריך העברי של הבחירה מתחת לשדה', () => {
    const { container } = render(<DateInput value="2026-12-20" onChange={() => {}} />)
    expect(container.querySelector('input')!.type).toBe('date')
    expect(container.querySelector('.date-input')!.getAttribute('data-heb')).toBe('י׳ טבת תשפ״ז')
    const empty = render(<DateInput value="" onChange={() => {}} />).container
    expect(empty.querySelector('.date-input[data-heb]')).toBeNull()
  })
})
