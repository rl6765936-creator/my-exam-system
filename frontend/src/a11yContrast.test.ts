// נגישות (FIX72, סריקה 9 פרק ג): ניגודיות לפי ערכי ה-CSS. WCAG 2.1 AA: ‏4.5:1 לטקסט רגיל, ‏3:1 לרכיבים שאינם טקסט.
// במקום opacity (שמערבב את הטקסט עם הרקע ומוריד את היחס) משתמשים בצבע טקסט מלא ובסימון נוסף (קו חוצה, קווקוו).
import { describe, expect, it } from 'vitest'
import css from './styles.css?raw'
import admin from './pages/Admin.tsx?raw'
import calls from './pages/Calls.tsx?raw'
import eventPage from './pages/EventPage.tsx?raw'
import secretaryToday from './pages/SecretaryToday.tsx?raw'
import slots from './pages/Slots.tsx?raw'

type RGB = number[]
const hex = (s: string): RGB => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16))
const lum = (c: RGB) => {
  const v = c.map((x) => x / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4))
  return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
}
const ratio = (a: RGB, b: RGB) => { const [x, y] = [lum(a), lum(b)]; return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05) }
const token = (n: string) => hex(css.match(new RegExp(`--${n}:\\s*(#[0-9a-fA-F]{6})`))![1])

/** גוף הכלל של בורר מסוים (גם כשהוא חלק מרשימת בוררים). */
const plain = css.replace(/\/\*[\s\S]*?\*\//g, '')
const rule = (sel: string) => {
  const bodies = [...plain.matchAll(/([^{}]+)\{([^}]*)\}/g)]
    .filter((m) => m[1].split(',').map((x) => x.trim()).includes(sel)).map((m) => m[2])
  expect(bodies.length, `אין כלל ל-${sel}`).toBeGreaterThan(0)
  return bodies.join(';')
}
const prop = (body: string, name: string) => body.match(new RegExp(`(?:^|;)\\s*${name}:\\s*([^;]+)`))?.[1].trim()
/** צבע מתוך ערך CSS: ‏#rrggbb או var(--x). */
const colorOf = (v: string | undefined) => {
  expect(v, 'אין צבע').toBeTruthy()
  const t = v!.match(/var\(--([\w-]+)\)/)
  return t ? token(t[1]) : hex(v!.match(/#[0-9a-fA-F]{6}/)![0])
}

describe('ניגודיות: בלי טקסט מעומעם בשקיפות', () => {
  it('K1 ימים מחוץ לחודש/לשנה בלוח: בלי opacity, וטקסט ink-2 על רקע הקווקוו', () => {
    for (const sel of ['.month .md.out', '.day.out']) {
      const body = rule(sel)
      expect(prop(body, 'opacity'), sel).toBeUndefined()
      const fg = colorOf(prop(body, 'color'))
      for (const bg of ['sheet', 'sheet-2']) expect(ratio(fg, token(bg)), `${sel} על ${bg}`).toBeGreaterThanOrEqual(4.5)
    }
  })
  it('K2 כותרות קבוצה בתפריט הצדי של הצוות (.nav-sec, ‏13px)', () => {
    const body = rule('.nav-sec')
    expect(prop(body, 'opacity')).toBeUndefined()
    expect(ratio(colorOf(prop(body, 'color')), token('green'))).toBeGreaterThanOrEqual(4.5)
  })
  it('K3 אירוע מבוטל בלוח הצוות (.ev.cancelled): בלי opacity, עם קו חוצה, ושורת המשנה קריאה', () => {
    const body = rule('.ev.cancelled')
    expect(prop(body, 'opacity')).toBeUndefined()
    expect(prop(body, 'text-decoration')).toContain('line-through')
    const bg = colorOf(prop(body, 'background'))
    expect(ratio(colorOf(prop(rule('.ev .ev-s'), 'color')), bg), 'שורת המשנה').toBeGreaterThanOrEqual(4.5)
    expect(ratio(colorOf(prop(body, 'color')), bg), 'הכותרת').toBeGreaterThanOrEqual(4.5)
  })
  it('K4 שורות לא פעילות/מבוטלות: מחלקת dimmed במקום opacity בקוד המסכים', () => {
    const files = { admin, calls, eventPage, secretaryToday, slots }
    for (const [name, src] of Object.entries(files)) {
      expect(src, `${name}: opacity בקוד`).not.toMatch(/opacity:\s*0?\.\d/)
      // Admin אחרי העיצוב מחדש מסמן 'לא פעיל' בצ'יפ טקסטואלי (StaffRow) ולא בעמעום, לכן אין בו dimmed
      // מסך המזכירה (V6): פריט של מרכזת אחרת מסומן ב-sx-dim, גם הוא בלי opacity
      if (name === 'secretaryToday') expect(src, `${name}: אין sx-dim`).toContain('sx-dim')
      else if (name !== 'admin') expect(src, `${name}: אין dimmed`).toContain('dimmed')
    }
    const body = rule('.dimmed')
    expect(prop(body, 'opacity')).toBeUndefined()
    const fg = colorOf(prop(body, 'color'))
    for (const bg of ['sheet', 'sheet-2']) {
      expect(ratio(fg, token(bg)), `טקסט על ${bg}`).toBeGreaterThanOrEqual(4.5)
      expect(ratio(colorOf(prop(rule('.dimmed .faint'), 'color')), token(bg)), `faint על ${bg}`).toBeGreaterThanOrEqual(4.5)
    }
  })
  it('K5 מפת העומס: התנגשות צפויה על עומס בינוני (טקסט על צהוב 14px)', () => {
    expect(ratio(colorOf(prop(rule('.heat button.l2.x-clash span'), 'color')), token('marker'))).toBeGreaterThanOrEqual(4.5)
    // המסגרת האדומה היא רכיב שאינו טקסט: ‏3:1 מספיק
    expect(ratio(token('brick'), token('marker'))).toBeGreaterThanOrEqual(3)
  })
})

describe('קו הפוקוס בשדות (WCAG 2.1 ‏1.4.11)', () => {
  it('L1 input:focus לא מחליף את הקו הכהה בקו צהוב שלא נראה על הנייר', () => {
    const body = rule('input:focus')
    const color = colorOf(prop(body, 'outline')!.match(/(var\([^)]+\)|#[0-9a-fA-F]{6})/)![0])
    for (const bg of ['paper', 'sheet']) expect(ratio(color, token(bg)), `קו הפוקוס מול ${bg}`).toBeGreaterThanOrEqual(3)
  })
})
