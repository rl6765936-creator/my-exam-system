import type { CSSProperties, ReactNode } from 'react'
import { Link } from 'react-router-dom'

/**
 * רכיבי עיצוב משותפים לאזור הצוות (design-staff.css, כיתות st-*). רק מבנה ושמות כיתות, בלי לוגיקה עסקית.
 * מסך חדש בנוי מהם: StaffHead, StatTiles, Chip, Dot, DefList, StaffEmpty, ואת התיבה (st-split) בונים ישירות עם הכיתות.
 */
export type Tone = 'blue' | 'red' | 'green' | 'yellow' | 'gray'

const chipCls = (t: Tone) => (t === 'blue' ? 'st-chip' : `st-chip st-chip-${t}`)
const dotCls = (t: Tone) => (t === 'yellow' ? 'st-dot' : `st-dot st-dot-${t === 'blue' ? 'gray' : t}`)

/** תגית קטנה (כדורית). tone: blue ברירת מחדל, red דחוף, green אושר, yellow ממתין, gray ניטרלי */
export function Chip({ tone = 'blue', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={chipCls(tone)}>{children}</span>
}

/** נקודת מצב (דקורטיבית). המשמעות צריכה להופיע גם בטקסט, לכן label הוא טקסט לקוראי מסך בלבד */
export function Dot({ tone = 'yellow', label }: { tone?: Tone; label?: string }) {
  return <span className={dotCls(tone)} role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true} />
}

/** כותרת עמוד: h1 בסריף, שורת משנה, ופעולות בצד */
export function StaffHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <div className="st-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="st-sub">{sub}</p>}
      </div>
      {children && <div className="st-head-actions">{children}</div>}
    </div>
  )
}

export type Tile = { key: string; value: ReactNode; label: string; /** 0..100 */ pct?: number; color?: string; to?: string }

/** שורת אריחי מדדים עם פס התקדמות צבעוני. color: ערך CSS (למשל var(--d-red)) */
export function StatTiles({ tiles }: { tiles: Tile[] }) {
  return (
    <div className="st-tiles">
      {tiles.map((t) => {
        const inner = (
          <>
            <b className="st-num">{t.value}</b>
            <span>{t.label}</span>
            <i className="st-tile-bar" style={{ ['--w' as string]: `${Math.max(0, Math.min(100, t.pct ?? 0))}%`, ...(t.color ? { ['--c' as string]: t.color } : {}) } as CSSProperties} />
          </>
        )
        return t.to
          ? <Link key={t.key} to={t.to} className="st-tile" data-testid={`tile-${t.key}`}>{inner}</Link>
          : <div key={t.key} className="st-tile" data-testid={`tile-${t.key}`}>{inner}</div>
      })}
    </div>
  )
}

/** רשימת הגדרות (שם שדה וערכו), כמו בפירוט בתיבה. שורה בלי ערך לא מוצגת */
export function DefList({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="st-dl">
      {rows.filter(([, v]) => v !== null && v !== undefined && v !== false && v !== '').map(([k, v]) => (
        <div key={k} style={{ display: 'contents' }}><dt>{k}</dt><dd>{v}</dd></div>
      ))}
    </dl>
  )
}

/** מצב ריק רגוע: כותרת סריף והסבר */
export function StaffEmpty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="st-empty" role="status">
      <span className="st-empty-title">{title}</span>
      {children}
    </div>
  )
}
