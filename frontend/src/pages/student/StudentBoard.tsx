// הלוח של התלמידה (S1 #149, עיצוב V5): לוח אחד על דף לבן – שבוע (רשימה על שורות מחברת, ברירת מחדל) או חודש עברי,
// כל כותרת אירוע על מרקר בצבע הסוג, הדפסה בשלוש צורות, וחלונית הפרטים.
import { type KeyboardEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { dayName, gregFull, greg, hebDate, hebDay, hebMonthTitle, hebParts, hebRange, parse, short, WEEKDAYS } from '../../dates'
import { HDate } from '../../components/HDate'
import { T } from '../../texts'
import '../../design-board.css'
import '../../design-board-v5.css'
import { EV_TYPES, Icon } from '../../ui'
import {
  type BoardData, type BoardItem, type BoardTab, boardVisible, byTime, canNext, canPrev, clampToYear, gregMonths, gregRange, inTab,
  itemIcon, markOf, move, onDay, type View, viewDays, viewRange, type Year,
} from './board'

const B = T.student.board
const isSat = (d: string) => parse(d).getDay() === 6
const MAX_CHIPS = 2
/** זוהר עדין סביב אירוע חדש או שהוזז: דקה אחת מהרגע שהלוח מוצג (טיימר אחד לכל הלוח), ואז דועך. */
const GLOW_MS = 60_000
const fresh = (it: BoardItem) => it.is_new || it.moved

type PrintMode = 'week' | 'month' | 'all'

/** תגיות קטנות ליד הכותרת: התמחות, "חדש", "הוזז", "ממתין". */
function Flags({ it, showSpec }: { it: BoardItem; showSpec?: boolean }) {
  return (
    <>
      {showSpec && it.specialization && <span className="v5-tag" data-testid="spec-tag">{it.specialization}</span>}
      {it.is_new && <span className="v5-tag v5-new" data-tag="new">{B.tagNew}</span>}
      {it.moved && <span className="v5-tag v5-moved" data-tag="moved">{B.tagMoved}</span>}
    </>
  )
}

/** שורת אירוע בלוח השבועי: שעה (מודגשת), הכותרת על מרקר, ותגיות. חג – שורה שקטה; מועד השלמה כללי – קו מקווקו. */
export function BoardLine({ it, onOpen, showSpec }: { it: BoardItem; onOpen: (it: BoardItem) => void; showSpec?: boolean }) {
  const mark = markOf(it)
  if (it.kind === 'holiday') {
    return <button className="v5-line v5-hol" data-kind="holiday" onClick={() => onOpen(it)}><span className="v5-nm">{it.title}</span></button>
  }
  if (it.kind === 'makeup_general') {
    return (
      <button className="v5-line soft" title={it.title} onClick={() => onOpen(it)} data-kind="makeup_general">
        <span className="v5-tm">{it.time}</span><span className="v5-nm mkr-gen">{B.generalMakeup} {it.time}</span>
      </button>
    )
  }
  return (
    <button className="v5-line" onClick={() => onOpen(it)} data-kind={it.kind} data-type={it.type}>
      <span className="v5-tm">{it.time}</span>
      <span className={'v5-nm mkr-' + mark + (fresh(it) ? ' v5-fresh' : '')}>{it.title}</span>
      {/* בהדפסה: מילת הסוג, כדי שהלוח יהיה קריא גם בשחור-לבן */}
      <span className="print-only small-tag"> ({it.type_label})</span>
      <Flags it={it} showSpec={showSpec} />
    </button>
  )
}

/** שבב קצר בתא של החודש: שורה אחת, בלי גלישה. */
function MonthChip({ it, onOpen }: { it: BoardItem; onOpen: (it: BoardItem) => void }) {
  const mark = markOf(it)
  const text = it.kind === 'holiday' ? it.title : it.kind === 'makeup_general' ? `${B.generalMakeup} ${it.time}` : `${it.time} ${it.title}`
  return (
    <button className={'v5-chip' + (it.kind === 'holiday' ? ' v5-hol' : '') + (fresh(it) ? ' v5-fresh' : '')} title={it.title} onClick={() => onOpen(it)}
      data-kind={it.kind} data-type={it.type}>
      <span className={'v5-nm mkr-' + mark}>{text}</span>
      <span className="print-only small-tag"> ({it.type_label})</span>
      {it.is_new && <span className="v5-tag v5-new" data-tag="new">{B.tagNew}</span>}
      {it.moved && <span className="v5-tag v5-moved" data-tag="moved">{B.tagMoved}</span>}
    </button>
  )
}

/** שורה של יום ברשימה (גם בשבוע וגם בהדפסת הלוח הכללי). */
function DayRow({ d, today, items, onOpen, showSpec }: { d: string; today: string; items: BoardItem[]; onOpen: (it: BoardItem) => void; showSpec?: boolean }) {
  return (
    <div data-date={d} role="group" aria-label={`${dayName(d)} ${short(d)}`} className={'v5-r' + (d === today ? ' today' : '')}>
      <div className="v5-d">
        <b>{dayName(d)}</b>
        <span>{hebDate(d)} · {greg(d)}{d === today ? ` · ${B.todayMark}` : ''}</span>
      </div>
      <div className="v5-evs">
        {items.length ? items.map((it) => <BoardLine key={it.id} it={it} onOpen={onOpen} showSpec={showSpec} />)
          : <div className="v5-none">{B.noEventsToday}</div>}
      </div>
    </div>
  )
}

/** חץ קבוע (SVG), לא תלוי בכיוון הטקסט: הקודם מימין מצביע ימינה, הבא משמאל מצביע שמאלה. */
function Chevron({ dir }: { dir: 'left' | 'right' }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
      <path d={dir === 'right' ? 'M9 5l7 7-7 7' : 'M15 5l-7 7 7 7'} />
    </svg>
  )
}

/** תפריט קטן שנפתח מכפתור: נסגר בבחירה, ב-Escape ובלחיצה מחוץ לו. */
function useMenu() {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const out = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false) }
    const key = (e: globalThis.KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', out)
    document.addEventListener('keydown', key)
    return () => { document.removeEventListener('mousedown', out); document.removeEventListener('keydown', key) }
  }, [open])
  return { open, setOpen, ref }
}

/** הלוח: שבוע (ברירת מחדל) או חודש עברי, דפדוף בתוך שנת הלימודים, סינון, הדפסה, ומקרא שקט. */
export function StudentCalendar({ items, tabs, year, today, student, onOpen, duties }: {
  items: BoardItem[]; tabs: BoardTab[]; year: Year; today: string; student?: BoardData['student']; onOpen: (it: BoardItem) => void
  /** מספר החובות הפתוחות (חסר או 0 = "אין חובות פתוחות") */
  duties?: number
}) {
  const [tab, setTab] = useState('all')
  const [view, setView] = useState<View>('week')
  const [anchor, setAnchor] = useState(() => clampToYear(today, year))
  const [printing, setPrinting] = useState<{ mode: PrintMode; view: View; anchor: string } | null>(null)
  const [glow, setGlow] = useState(true)
  useEffect(() => {
    const t = setTimeout(() => setGlow(false), GLOW_MS)
    return () => clearTimeout(t)
  }, [])
  const filter = useMenu()
  const print = useMenu()
  const panelId = useId()
  const shown = boardVisible(items).filter((i) => inTab(i, tab))
  const days = viewDays(view, anchor)
  const [from, to] = viewRange(view, anchor)
  const hebMonth = hebParts(anchor).month
  const showSpec = tab === 'all'
  const maxChips = printing?.mode === 'month' ? Infinity : MAX_CHIPS
  const labelOf = (x?: BoardTab) => (!x || x.key === 'all' ? B.filterAll : x.label)
  const tabLabel = labelOf(tabs.find((x) => x.key === tab) ?? tabs[0])
  const hebTitle = view === 'week' ? hebRange(from, to) : hebMonthTitle(from)
  const gregTitle = view === 'week' ? gregRange(from, to) : gregMonths(from, to)
  const dayLabel = (d: string) => `${dayName(d)} ${short(d)}`
  const printDate = `${hebDate(today, true)} (${gregFull(today)})`
  const mode: PrintMode = printing?.mode ?? view
  const periodText = mode === 'all' ? B.printAllPeriod(printDate) : `${hebTitle} ${gregTitle}`
  const printTitle = mode === 'all' ? B.printTitleAll : mode === 'week' ? B.printTitleWeek(`${hebTitle} (${gregTitle})`) : B.printTitleMonth(`${hebTitle} (${gregTitle})`)
  const titleRef = useRef(printTitle)
  titleRef.current = printTitle

  // הדפסה: מעבירים את הלוח לתצוגה המבוקשת, מדפיסים, וחוזרים למה שהוצג (גם אם החלון נסגר בלי להדפיס)
  const startPrint = (m: PrintMode) => {
    print.setOpen(false)
    if (m === 'week') {
      setView('week')
      if (view === 'month') setAnchor(clampToYear(today, year))
    } else if (m === 'month') setView('month')
    setPrinting({ mode: m, view, anchor })
  }
  useEffect(() => {
    if (!printing) return
    const old = document.title
    let finished = false
    const done = () => {
      if (finished) return
      finished = true
      document.title = old
      setView(printing.view)
      setAnchor(printing.anchor)
      setPrinting(null)
    }
    const t = setTimeout(() => {
      document.title = titleRef.current
      window.addEventListener('afterprint', done, { once: true })
      window.print()
      done()
    }, 0)
    return () => { clearTimeout(t); window.removeEventListener('afterprint', done) }
  }, [printing])

  const weekHint = (d: string) => { const [a, b] = viewRange('week', d); return `${greg(a)}–${greg(b)}` }
  const printItems: [PrintMode, string, string][] = [
    ['week', view === 'week' ? B.printWeekShown : B.printWeekNow, weekHint(view === 'week' ? anchor : today)],
    ['month', B.printMonth, hebMonthTitle(view === 'month' ? from : anchor)],
    ['all', B.printAll, B.printAllHint],
  ]
  if (view === 'month') printItems.unshift(printItems.splice(1, 1)[0])

  // שבוע/חודש כלשוניות לפי תבנית WAI-ARIA (FIX72): לשונית אחת בסדר ה-Tab, חצים מעבירים ובוחרים. בימין-לשמאל חץ שמאלה הוא "הבאה".
  const viewTabs: [View, string][] = [['week', B.week], ['month', B.month]]
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const onViewKey = (e: KeyboardEvent, i: number) => {
    const step: Record<string, number> = { ArrowLeft: 1, ArrowRight: -1 }
    const j = e.key in step ? (i + step[e.key] + 2) % 2 : e.key === 'Home' ? 0 : e.key === 'End' ? 1 : -1
    if (j < 0) return
    e.preventDefault()
    setView(viewTabs[j][0])
    tabRefs.current[viewTabs[j][0]]?.focus()
  }

  const upcoming = [...shown.filter((i) => i.date >= today)].sort((a, b) => a.date.localeCompare(b.date) || byTime(a, b))
  const upcomingDays = [...new Set(upcoming.map((i) => i.date))]

  let body: ReactNode
  if (view === 'week') {
    const rest: string[] = []
    const rows: ReactNode[] = []
    for (const d of days) {
      const list = onDay(shown, d)
      if (list.length || d === today) rows.push(<DayRow key={d} d={d} today={today} items={list} onOpen={onOpen} showSpec={showSpec} />)
      else rest.push(WEEKDAYS[parse(d).getDay()])
    }
    body = (
      <div className="v5-list" data-testid="week">
        {rows}
        {rest.length > 0 && <div className="v5-rest"><b>{B.noEventsRest}</b><span>{rest.join(' · ')}</span></div>}
      </div>
    )
  } else {
    body = (
      <div className="v5-month" data-testid="month">
        <div className="v5-mh">{WEEKDAYS.map((w) => <div key={w}>{w}</div>)}</div>
        <div className="v5-mg">
          {days.map((d) => {
            const list = onDay(shown, d)
            const p = hebParts(d)
            const more = list.length - maxChips
            return (
              <div key={d} data-date={d} role="group" aria-label={dayLabel(d)}
                className={'v5-c' + (p.month !== hebMonth ? ' out' : '') + (isSat(d) ? ' sat' : '') + (d === today ? ' today' : '')}>
                <div className="v5-n"><b>{hebDay(d)}{p.day === 1 ? ' ' + p.month : ''}</b><small>{parse(d).getDate()}.{parse(d).getMonth() + 1}</small></div>
                {list.slice(0, maxChips).map((it) => <MonthChip key={it.id} it={it} onOpen={onOpen} />)}
                {more > 0 && (
                  <button className="v5-more" aria-label={B.moreEventsLabel(more, dayLabel(d))} onClick={() => { setAnchor(d); setView('week') }}><span dir="ltr">{B.moreEvents(more)}</span></button>
                )}
              </div>
            )
          })}
        </div>
      </div>
    )
  }

  return (
    <section className={'v5 stack-sm' + (glow ? ' v5-glow' : '') + (printing?.mode === 'all' ? ' v5-printing-all' : '')}>
      {student && (
        <div className="print-only print-header" data-testid="print-header">
          <h1>{student.name}</h1>
          <div>{B.printClass}: {student.home_class ?? ''}{student.specializations.length > 0 && <> · {B.printSpecs}: {student.specializations.join(', ')}</>}</div>
          <div>{B.printPeriod}: {periodText}{tab !== 'all' && tabLabel ? ` · ${B.printTab}: ${tabLabel}` : ''} · {B.printedOn(printDate)}</div>
        </div>
      )}
      <div className="v5-sheet">
        <div className="v5-bar no-print">
          <div className="v5-tabs" role="tablist" aria-label={B.viewLabel}>
            {viewTabs.map(([v, l], i) => (
              <button key={v} role="tab" id={`${panelId}-${v}`} aria-selected={view === v} aria-controls="board-panel" tabIndex={view === v ? 0 : -1}
                ref={(el) => { tabRefs.current[v] = el }} onKeyDown={(e) => onViewKey(e, i)} className={view === v ? 'on' : ''} onClick={() => setView(v)}>{l}</button>
            ))}
          </div>
          <div className="v5-rng">
            <button className="v5-ar" aria-label={B.prev} disabled={!canPrev(view, anchor, year)} onClick={() => setAnchor(move(view, anchor, -1, year))}><Chevron dir="right" /></button>
            <div className="v5-t" data-testid="period" aria-live="polite">
              <span className="v5-t-main">{hebTitle}</span>{' '}<small>{gregTitle}</small>
            </div>
            <button className="v5-ar" aria-label={B.next} disabled={!canNext(view, anchor, year)} onClick={() => setAnchor(move(view, anchor, 1, year))}><Chevron dir="left" /></button>
            <button className="v5-today" onClick={() => setAnchor(clampToYear(today, year))}>{B.today}</button>
          </div>
          <div className="v5-acts">
            <div className="v5-menu-wrap" ref={filter.ref}>
              <button className="v5-act" aria-haspopup="menu" aria-expanded={filter.open} onClick={() => filter.setOpen(!filter.open)}>
                {B.filterLabel}: {tabLabel} <span aria-hidden="true">▾</span>
              </button>
              {filter.open && (
                <div className="v5-menu v5-filter-menu">
                  <p className="v5-menu-hint" id={`${panelId}-fh`}>{B.filterHint}</p>
                  <div role="menu" aria-label={B.filterMenu} aria-describedby={`${panelId}-fh`} className="v5-menu-items">
                    {tabs.map((x) => (
                      <button key={x.key} role="menuitemradio" aria-checked={tab === x.key} className={tab === x.key ? 'hl' : ''}
                        onClick={() => { setTab(x.key); filter.setOpen(false) }}>{labelOf(x)}</button>
                    ))}
                  </div>
                </div>
              )}
            </div>
            <div className="v5-menu-wrap" ref={print.ref}>
              <button className="v5-act" aria-haspopup="menu" aria-expanded={print.open} onClick={() => print.setOpen(!print.open)}>
                <Icon name="print" /> {B.print} <span aria-hidden="true">▾</span>
              </button>
              {print.open && (
                <div className="v5-menu v5-print-menu" role="menu" aria-label={B.printMenu}>
                  {printItems.map(([m, label, hint], i) => (
                    <button key={m} role="menuitem" className={i === 0 ? 'hl' : ''} data-print={m} onClick={() => startPrint(m)}>
                      <span>{label}</span><small>{hint}</small>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
        <div role="tabpanel" id="board-panel" aria-labelledby={`${panelId}-${view}`} className="v5-panel">{body}</div>
        {printing?.mode === 'all' && (
          <div className="print-only v5-all" data-testid="print-all">
            {upcomingDays.length ? upcomingDays.map((d) => <DayRow key={d} d={d} today={today} items={onDay(upcoming, d)} onOpen={onOpen} showSpec={showSpec} />)
              : <p>{B.printAllEmpty}</p>}
          </div>
        )}
      </div>
      <BoardFooter duties={duties} />
    </section>
  )
}

/** תחתית שקטה: מקרא של מרקרים, "הלוח עוד בתנועה" על מרקר צהוב בהיר, ושורת החובות הפתוחות. */
export function BoardFooter({ duties }: { duties?: number }) {
  return (
    <div className="v5-foot">
      <Legend />
      <NotFinal />
      <span className="v5-duties" data-testid="duties-line">
        {duties ? <Link to="/me/makeups" className="d-link">{B.duties(duties)}</Link> : B.noDuties}
      </span>
    </div>
  )
}

/** "שימי לב": הלוח עוד בתנועה. */
export function NotFinal() {
  return <mark className="v5-note" data-testid="not-final" aria-label={B.notFinalTitle}>{B.notFinalShort}</mark>
}

/** מקרא: מדגמי מרקר קטנים בשורה אחת. */
export function Legend() {
  const items: [string, string][] = [['exam', B.legendExam], ['mine', B.legendMine], ['sub', B.legendSub], ['act', B.legendAct], ['gen', B.legendGen]]
  return (
    <div className="v5-legend" role="group" aria-label={B.legendTitle} data-testid="legend">
      {items.map(([k, l]) => <span key={k} className="v5-lg"><i className={'v5-sw mkr-' + k} aria-hidden="true" />{l}</span>)}
    </div>
  )
}

/** חלונית פרטי אירוע (עסקי §5.2.2): שם או מקצוע, תאריך, שעה וקבוצה תמיד; משך, מורה ותיאור רק אם מולאו;
 * בפרויקט – תקופת עבודה. בלי הערות פנימיות, קבצים ורשימת משתתפות (השרת לא שולח אותם). */
export function EventDetails({ e }: { e: BoardItem }) {
  const c = EV_TYPES[e.type]?.color
  return (
    <div className="stack" data-testid="event-details">
      <div className="row wrap">
        <span className="tag" style={c ? { color: c, borderColor: c } : undefined}><Icon name={itemIcon(e)} /> {e.type_label}</span>
        {e.moved && <span className="tag">{B.tagMoved}</span>}
      </div>
      <div style={{ fontSize: 20 }}>
        <b><HDate d={e.date} long /></b>{e.time && <> · <span className="num">{e.time}</span></>}
      </div>
      {e.group && <div>{B.details.group}: {e.group}</div>}
      {e.work_period && <div>{B.details.workPeriod(short(e.work_period.from), short(e.work_period.to))}</div>}
      {!!e.duration_minutes && <div>{B.details.duration(e.duration_minutes)}</div>}
      {e.teacher_name && <div>{B.details.teacher(e.teacher_name)}</div>}
      {e.description && <div className="note plain" style={{ whiteSpace: 'pre-line' }}>{e.description}</div>}
    </div>
  )
}
