import { useId, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, ReactNode } from 'react'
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

/* ==========================================================================
   V6 (עיצוב סופי של הצוות): פס תהליך, מלבן עם לשוניות צדיות ועימוד, כרטיסי בית, מקרא נקודות ללוח חודשי.
   ========================================================================== */

/** גודל עמוד ברירת מחדל ברשימות הצוות. אף רשימה לא מוצגת כולה. */
export const STAFF_PAGE_SIZE = 8

export type PipelineStep = { key: string; label: string; count?: number; /** הסבר קצר למה שהמספר סופר (tooltip וכיתוב קטן) */ hint?: string }

/** פס תהליך בראש מסך תהליך: שלבים עם מספר, השלב הפעיל מודגש (צהוב). onStep אופציונלי: בלעדיו השלבים לא לחיצים. */
export function StaffPipeline({ steps, active, onStep, label = 'שלבי התהליך' }: { steps: PipelineStep[]; active?: string; onStep?: (key: string) => void; label?: string }) {
  return (
    <ol className="st-pipe" aria-label={label}>
      {steps.map((s) => {
        const on = s.key === active
        const body = (
          <>
            <span className="st-pipe-n st-num">{s.count ?? ''}</span>
            <span className="st-pipe-l">{s.label}</span>
            {s.hint && <small className="st-pipe-h">{s.hint}</small>}
          </>
        )
        return (
          <li key={s.key} className={'st-pipe-step' + (on ? ' st-pipe-on' : '')} aria-current={on ? 'step' : undefined}>
            {onStep
              ? <button type="button" className="st-pipe-btn" title={s.hint} onClick={() => onStep(s.key)}>{body}</button>
              : <span className="st-pipe-btn" title={s.hint}>{body}</span>}
          </li>
        )
      })}
    </ol>
  )
}

export type PagerProps = { page: number; total: number; pageSize?: number; onPage: (page: number) => void }

/** עימוד: "מציג 4 מתוך 8", חיצים ומספרי עמודים (עמוד ראשון = 1). לא מוצג כשהכול בעמוד אחד, אלא אם always. */
export function StaffPager({ page, total, pageSize = STAFF_PAGE_SIZE, onPage, always }: PagerProps & { always?: boolean }) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  const cur = Math.min(Math.max(1, page), pages)
  if (pages === 1 && !always) return null
  const from = total ? (cur - 1) * pageSize + 1 : 0
  const to = Math.min(total, cur * pageSize)
  const nums: number[] = []
  for (let p = 1; p <= pages; p++) if (p === 1 || p === pages || Math.abs(p - cur) <= 1) nums.push(p)
  return (
    <nav className="st-pager" aria-label="עימוד">
      <span className="st-pager-info">{from === to ? `מציג ${to} מתוך ${total}` : `מציג ${from}–${to} מתוך ${total}`}</span>
      <span className="st-pager-btns">
        <button type="button" className="st-pg" aria-label="לעמוד הקודם" disabled={cur <= 1} onClick={() => onPage(cur - 1)}>›</button>
        {nums.map((p, i) => (
          <span key={p} style={{ display: 'contents' }}>
            {i > 0 && p - nums[i - 1] > 1 && <span className="st-pg-gap" aria-hidden="true">…</span>}
            <button type="button" className={'st-pg' + (p === cur ? ' st-pg-on' : '')} aria-current={p === cur ? 'page' : undefined} aria-label={`עמוד ${p}`} onClick={() => onPage(p)}>{p}</button>
          </span>
        ))}
        <button type="button" className="st-pg" aria-label="לעמוד הבא" disabled={cur >= pages} onClick={() => onPage(cur + 1)}>‹</button>
      </span>
    </nav>
  )
}

/** עימוד של מערך: מחזיר את פריטי העמוד הנוכחי ואת pager ל-StaffPanel. resetKey (למשל הלשונית) מחזיר לעמוד 1. */
export function usePaged<T>(items: T[], pageSize = STAFF_PAGE_SIZE, resetKey?: string | number) {
  const [state, setState] = useState<{ key: string | number | undefined; page: number }>({ key: resetKey, page: 1 })
  const pages = Math.max(1, Math.ceil(items.length / pageSize))
  const page = Math.min(state.key === resetKey ? state.page : 1, pages)
  const onPage = (p: number) => setState({ key: resetKey, page: p })
  return { page, pageItems: items.slice((page - 1) * pageSize, page * pageSize), pager: { page, total: items.length, pageSize, onPage } as PagerProps }
}

/** רשימת פריטים של מסך "רשימה ופירוט" (st-items) עם עימוד של 8 בעמוד. resetKey (למשל הסינון) מחזיר לעמוד 1. */
export function PagedItems<T>({ items, resetKey, render }: { items: T[]; resetKey?: string | number; render: (item: T) => ReactNode }) {
  const { pageItems, pager } = usePaged(items, undefined, resetKey)
  return (
    <>
      <ul className="st-items">{pageItems.map(render)}</ul>
      <StaffPager {...pager} />
    </>
  )
}

export type PanelTab = { key: string; label: ReactNode; count?: number; sub?: ReactNode; /** מספר אדום (דחוף) */ hot?: boolean; /** מאפיינים נוספים ללשונית (למשל יעד שחרור בגרירה) */ props?: Record<string, unknown> }

/**
 * מלבן עם לשוניות אנכיות בצד (קצה צהוב ללשונית הפעילה, מספר על כל לשונית), אזור תוכן ועימוד מובנה.
 * children = רק העמוד הנוכחי (usePaged); pager מוצג בתחתית. empty מוצג כשאין children.
 */
export function StaffPanel({ tabs, activeTab, onTab, children, pager, empty, label }: {
  tabs: PanelTab[]; activeTab: string; onTab: (key: string) => void; children?: ReactNode; pager?: PagerProps; empty?: ReactNode; label?: string
}) {
  const id = useId()
  const refs = useRef<Record<string, HTMLButtonElement | null>>({})
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const d = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0
    if (!d) return
    e.preventDefault()
    const n = tabs[(i + d + tabs.length) % tabs.length]
    onTab(n.key)
    refs.current[n.key]?.focus()
  }
  return (
    <div className="st-panel">
      <div className="st-panel-tabs" role="tablist" aria-orientation="vertical" aria-label={label}>
        {tabs.map((t, i) => {
          const on = t.key === activeTab
          return (
            <button key={t.key} ref={(el) => { refs.current[t.key] = el }} type="button" role="tab" id={`${id}-t-${t.key}`} aria-selected={on} aria-controls={`${id}-p`}
              tabIndex={on ? 0 : -1} className={'st-ptab' + (on ? ' st-ptab-on' : '')} onClick={() => onTab(t.key)} onKeyDown={(e) => onKey(e, i)} {...t.props}>
              <span className="st-ptab-l">{t.label}{t.sub && <small>{t.sub}</small>}</span>
              {t.count !== undefined && <span className={'st-ptab-n st-num' + (t.hot ? ' st-ptab-hot' : '')}>{t.count}</span>}
            </button>
          )
        })}
      </div>
      <div className="st-panel-body" role="tabpanel" id={`${id}-p`} aria-labelledby={`${id}-t-${activeTab}`}>
        <div className="st-panel-content">{children ?? empty}</div>
        {pager && <StaffPager {...pager} />}
      </div>
    </div>
  )
}

/** שורה ברשימה בתוך StaffPanel: עיגול (ראשי תיבות), שם, שורת משנה, תגיות וכפתור פתיחה בקצה. onOpen הופך את השם ללחיץ. */
export function StaffRow({ name, sub, avatar, avatarIdx = 0, chips, action, hot, onOpen, label, title, rowProps }: {
  rowProps?: Record<string, unknown>
  name: ReactNode; sub?: ReactNode; avatar?: ReactNode; avatarIdx?: number; chips?: ReactNode; action?: ReactNode; hot?: boolean; onOpen?: () => void; label?: string; title?: string
}) {
  return (
    <div className={'st-row' + (onOpen ? ' st-row-click' : '')} {...rowProps}>
      {avatar !== undefined && <span className={'st-av st-av-' + (avatarIdx % 4)} aria-hidden="true">{avatar}</span>}
      <div className="st-row-main">
        {onOpen ? <button type="button" className="st-row-name" aria-label={label} title={title} onClick={onOpen}>{name}</button> : <b className="st-row-name">{name}</b>}
        {sub && <span className="st-row-sub">{sub}</span>}
      </div>
      {chips && <span className="st-row-chips">{chips}</span>}
      {action !== undefined ? action : onOpen && <span className={'st-btn st-btn-sm' + (hot ? ' st-btn-primary' : '')} aria-hidden="true">פתיחה</span>}
    </div>
  )
}

export type HomeCard = { key: string; label: string; value: ReactNode; caption: string; cta: string; to: string; /** כרטיס מודגש (צהוב עדין) */ hot?: boolean }

/** שלושת הכרטיסים הגדולים של מסך הבית: כותרת קטנה, מספר בסריף גדול, כיתוב וקישור. */
export function StaffHomeCards({ cards }: { cards: HomeCard[] }) {
  return (
    <div className="st-hcards">
      {cards.map((c) => (
        <section key={c.key} className={'st-hcard' + (c.hot ? ' st-hcard-hot' : '')} data-testid={`hcard-${c.key}`} aria-label={c.label}>
          <span className="st-hcard-k">{c.label}</span>
          <b className="st-hcard-n st-num">{c.value}</b>
          <span className="st-hcard-c">{c.caption}</span>
          <Link className="st-hcard-go" to={c.to}>{c.cta} ‹</Link>
        </section>
      ))}
    </div>
  )
}

/* ---------- לוח חודשי בנקודות ---------- */

/** צבעי הנקודות (החלטת הבעלים): מבחן ירוק כהה, הגשה זהוב-חום, פעילות או סדנה ירוק בהיר. */
export const DOT_COLORS = {
  exam: '#1F5F4A',
  submission: '#8A6D00',
  activity: '#4F7A28',
  external_exam: '#A8382A',
  project: '#6D3B5E',
  trip: '#2D6F86',
  makeup: '#2B5FD9',
} as const
export type DotKind = keyof typeof DOT_COLORS
export const DOT_LABELS: Record<DotKind, string> = {
  exam: 'מבחן', submission: 'הגשה', activity: 'פעילות או סדנה', external_exam: 'מבחן חיצוני', project: 'פרויקט', trip: 'טיול', makeup: 'מועד השלמה',
}
/** סוג אירוע בשרת לסוג נקודה */
export const dotKindOf = (type: string): DotKind => (type === 'internal_exam' ? 'exam' : type in DOT_COLORS ? (type as DotKind) : 'activity')

/** מקרא נקודות קטן וסגיר מעל הלוח. kinds: אילו סוגים להציג (ברירת מחדל כולם). */
export function DotsLegend({ kinds = Object.keys(DOT_COLORS) as DotKind[], defaultOpen = false }: { kinds?: DotKind[]; defaultOpen?: boolean }) {
  return (
    <details className="st-legend" open={defaultOpen}>
      <summary>מקרא הנקודות</summary>
      <ul>
        {kinds.map((k) => <li key={k}><i className="st-ldot" style={{ background: DOT_COLORS[k] }} />{DOT_LABELS[k]}</li>)}
      </ul>
    </details>
  )
}

export type MonthDay = {
  date: string
  /** מה שמוצג בתא (בדרך כלל היום העברי באותיות) */
  num: ReactNode
  /** שם לקורא מסך, למשל "י״ג טבת" */
  name: string
  dots: DotKind[]
  /** נקודות לחיצות: כל נקודה פותחת את הפריט שלה (אירוע או מועד השלמה). בלי זה הנקודות הן קישוט, ולחיצה על התא פותחת את פרטי היום */
  items?: { kind: DotKind; label: string; onOpen: () => void }[]
  today?: boolean
  off?: boolean
  /** מחוץ לחודש המוצג */
  out?: boolean
  note?: string
  /** מאפיינים נוספים לתא (יעד שחרור בגרירה) */
  props?: Record<string, unknown>
}

/** לוח חודשי: 7 עמודות, בכל תא מספר היום ונקודות צבע. לחיצה על יום בוחרת אותו (selected); פרטיו מוצגים מתחת על ידי הקורא. */
export function MonthDots({ days, weekdays, selected, onSelect, label }: { days: MonthDay[]; weekdays: string[]; selected?: string | null; onSelect: (date: string) => void; label?: string }) {
  return (
    <div className="st-month" aria-label={label}>
      <div className="st-month-wd" aria-hidden="true">{weekdays.map((w) => <span key={w}>{w}</span>)}</div>
      <div className="st-month-grid">
        {days.map((d) => (
          <div key={d.date} {...d.props}
            className={'st-md' + (d.out ? ' st-md-out' : '') + (d.off ? ' st-md-off' : '') + (d.today ? ' st-md-today' : '') + (selected === d.date ? ' st-md-sel' : '')}>
            {/* כפתור היום מכסה את כל התא (::after), והנקודות הלחיצות יושבות מעליו */}
            <button type="button" data-date={d.date} aria-pressed={selected === d.date} className="st-md-day"
              aria-label={`${d.name}${d.note ? `, ${d.note}` : ''}${d.dots.length ? `, ${d.dots.length} אירועים` : ''}`}
              onClick={() => onSelect(d.date)}>
              <b>{d.num}</b>
              {!d.items && d.dots.length > 0 && (
                <span className="st-md-dots" aria-hidden="true">
                  {d.dots.slice(0, 6).map((k, i) => <i key={i} className="st-ldot" style={{ background: DOT_COLORS[k] }} />)}
                </span>
              )}
            </button>
            {d.items && d.items.length > 0 && (
              <span className="st-md-dots">
                {d.items.slice(0, 6).map((it, i) => (
                  <button key={i} type="button" className="st-dotbtn" title={it.label} aria-label={it.label} onClick={it.onOpen}>
                    <i className="st-ldot" style={{ background: DOT_COLORS[it.kind] }} />
                  </button>
                ))}
                {d.items.length > 6 && <button type="button" className="st-dotbtn st-dotbtn-more" aria-label={`עוד ${d.items.length - 6}: פתיחת פרטי היום`} onClick={() => onSelect(d.date)}>+{d.items.length - 6}</button>}
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
