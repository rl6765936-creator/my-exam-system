// הלוח של התלמידה (S1 #149): פס 7 הימים, לשוניות, לוח שבועי/חודשי עם מקרא, וחלונית הפרטים.
import { type KeyboardEvent, useRef, useState } from 'react'
import { dayName, gregFull, hebDate, hebDay, parse, short, WD_SHORT, WEEKDAYS } from '../../dates'
import { HDate, HPeriod } from '../../components/HDate'
import { T } from '../../texts'
import '../../design-board.css'
import { EV_TYPES, Icon, Seg, typeIcon } from '../../ui'
import {
  type BoardData, type BoardItem, type BoardTab, canNext, canPrev, clampToYear, inTab, itemIcon, move, nextSevenDays, onDay,
  type View, viewDays, viewRange, type Year,
} from './board'

const B = T.student.board
const KIND_COLOR: Record<string, string> = { makeup_mine: '#2d6f86' }
const color = (it: BoardItem) => EV_TYPES[it.type]?.color || KIND_COLOR[it.kind] || '#1f5e4e'
const isSat = (d: string) => parse(d).getDay() === 6

/** פריט בלוח. חג – תגית; מועד השלמה כללי – בעדינות; אירוע ומבחן השלמה שלי – כרטיס עם סמל. */
export function BoardChip({ it, onOpen, full, showSpec }: { it: BoardItem; onOpen: (it: BoardItem) => void; full?: boolean; showSpec?: boolean }) {
  if (it.kind === 'holiday') {
    return <button className="tag chip-btn" onClick={() => onOpen(it)}><Icon name="holiday" /> {it.title}</button>
  }
  if (it.kind === 'makeup_general') {
    return (
      <button className="slot-chip soft" title={it.title} onClick={() => onOpen(it)} data-kind="makeup_general">
        <Icon name="makeup" /> {B.generalMakeup} {it.time}
      </button>
    )
  }
  return (
    <button className="ev" style={{ ['--c' as string]: it.pending ? '#6b6b6b' : color(it) }}
      onClick={() => onOpen(it)} data-kind={it.kind} data-type={it.type} data-pending={it.pending ? 'true' : undefined}>
      <div className="ev-t"><Icon name={itemIcon(it)} /> <span>{it.title}</span>
        {/* בהדפסה: מילת הסוג, כדי שהלוח יהיה קריא גם בשחור-לבן */}
        <span className="print-only small-tag"> ({it.type_label})</span></div>
      <div className="ev-s">
        <span className="ev-time">{it.time}{full && it.group ? ` · ${it.group}` : ''}</span>
        {(showSpec && it.specialization || it.is_new || it.moved || it.pending) && (
          <span className="ev-tags">
            {showSpec && it.specialization && <span className="tag spec-tag" data-testid="spec-tag">{it.specialization}</span>}
            {it.is_new && <span className="tag mark small-tag" data-tag="new">{B.tagNew}</span>}
            {it.moved && <span className="tag small-tag" data-tag="moved">{B.tagMoved}</span>}
            {it.pending && <span className="tag small-tag" data-tag="pending">{T.makeups.pendingNote}</span>}
          </span>
        )}
      </div>
    </button>
  )
}

/** פס "7 הימים הקרובים": כל המסגרות, מהיום ועד שישה ימים קדימה, גם בשבוע הבא (עסקי §5.2.2). */
export function UpcomingStrip({ items, today, onOpen }: { items: BoardItem[]; today: string; onOpen: (it: BoardItem) => void }) {
  const days = nextSevenDays(today)
  const empty = days.every((d) => !onDay(items, d).length)
  return (
    <section aria-labelledby="upcoming-title">
      <h2 id="upcoming-title" className="d-h2">{B.upcomingTitle}</h2>
      {empty && <p className="faint">{B.upcomingEmpty}</p>}
      <div className="strip" data-testid="upcoming">
        {days.map((d) => (
          <div key={d} className={'sd' + (d === today ? ' today' : '') + (isSat(d) ? ' sat' : '')} data-date={d}>
            <h3><span>{d === today ? B.today : dayName(d)}</span><span className="num faint"><HDate d={d} /></span></h3>
            <div className="stack-sm" style={{ marginTop: 6 }}>
              {onDay(items, d).map((it) => <BoardChip key={it.id} it={it} onOpen={onOpen} showSpec />)}
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

/** הלוח: לשוניות, שבוע (ברירת מחדל) או חודש, דפדוף בתוך שנת הלימודים, ומקרא. */
export function StudentCalendar({ items, tabs, year, today, student, onOpen, footer = true }: {
  items: BoardItem[]; tabs: BoardTab[]; year: Year; today: string; student?: BoardData['student']; onOpen: (it: BoardItem) => void
  /** מקרא והודעת "שימי לב" בתוך הלוח (ברירת מחדל). בדף הבית הם מוצגים מתחת לפס 7 הימים, ולכן שם: false */
  footer?: boolean
}) {
  const [tab, setTab] = useState('all')
  const [view, setView] = useState<View>('week')
  const [anchor, setAnchor] = useState(() => clampToYear(today, year))
  const shown = items.filter((i) => inTab(i, tab))
  const days = viewDays(view, anchor)
  const [from, to] = viewRange(view, anchor)
  const month = parse(anchor).getMonth()
  const title = view === 'week' ? <HPeriod from={from} to={to} /> : <HPeriod from={anchor} to={anchor} month />
  const printDate = `${hebDate(today, true)} (${gregFull(today)})`
  const tabLabel = tabs.find((x) => x.key === tab)?.label
  const inYear = (d: string) => d >= year.start && d <= year.end
  const dayLabel = (d: string) => `${WEEKDAYS[parse(d).getDay()]} ${short(d)}`
  // לשוניות לפי תבנית WAI-ARIA (FIX72): לשונית אחת בסדר ה-Tab, חצים מעבירים ובוחרים. בימין-לשמאל חץ שמאלה הוא "הבאה".
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const tabId = (key: string) => `board-tab-${key}`
  const focusKey = tabs.some((x) => x.key === tab) ? tab : tabs[0]?.key
  const onTabKey = (e: KeyboardEvent, i: number) => {
    const step: Record<string, number> = { ArrowLeft: 1, ArrowRight: -1 }
    const n = tabs.length
    const j = e.key in step ? (i + step[e.key] + n) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1
    if (j < 0) return
    e.preventDefault()
    setTab(tabs[j].key)
    tabRefs.current[tabs[j].key]?.focus()
  }
  return (
    <section className="stack-sm">
      {student && (
        <div className="print-only print-header" data-testid="print-header">
          <h1>{student.name}</h1>
          <div>{B.printClass}: {student.home_class ?? ''}{student.specializations.length > 0 && <> · {B.printSpecs}: {student.specializations.join(', ')}</>}</div>
          <div>{B.printPeriod}: {title}{tab !== 'all' && tabLabel ? ` · ${B.printTab}: ${tabLabel}` : ''} · {B.printedOn(printDate)}</div>
        </div>
      )}
      <div className="row spread no-print">
        <div className="row wrap" role="tablist" aria-label={B.tabsLabel}>
          {tabs.map((x, i) => (
            <button key={x.key} role="tab" id={tabId(x.key)} aria-selected={tab === x.key} aria-controls="board-panel"
              tabIndex={focusKey === x.key ? 0 : -1} ref={(el) => { tabRefs.current[x.key] = el }} onKeyDown={(e) => onTabKey(e, i)}
              className={'btn sm' + (tab === x.key ? ' mark' : '')} onClick={() => setTab(x.key)}>{x.label}</button>
          ))}
        </div>
        <div className="row">
          <button className="btn sm" disabled={!canPrev(view, anchor, year)} onClick={() => setAnchor(move(view, anchor, -1, year))}>{B.prev}</button>
          <b style={{ minWidth: 150, textAlign: 'center' }} data-testid="period" aria-live="polite">{title}</b>
          <button className="btn sm" disabled={!canNext(view, anchor, year)} onClick={() => setAnchor(move(view, anchor, 1, year))}>{B.next}</button>
          <Seg value={view} onChange={setView} options={[['week', B.week], ['month', B.month]]} />
          <button className="btn sm" onClick={() => window.print()}><Icon name="print" /> {B.print}</button>
        </div>
      </div>
      <div className="board-wrap">
      <div role="tabpanel" id="board-panel" aria-labelledby={tabId(tab)}>
      {view === 'week' ? (
        <div className="week" data-testid="week" style={{ gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
          {days.map((d) => <div key={'h' + d} className="dh"><b>{WEEKDAYS[parse(d).getDay()]}</b><span className="num"><HDate d={d} /></span></div>)}
          {days.map((d) => (
            <div key={d} data-date={d} role="group" aria-label={dayLabel(d)} className={'day' + (d === today ? ' today' : '') + (isSat(d) ? ' holiday' : '') + (inYear(d) ? '' : ' out')} style={{ minHeight: 220 }}>
              {onDay(shown, d).map((it) => <BoardChip key={it.id} it={it} onOpen={onOpen} full showSpec={tab === 'all'} />)}
            </div>
          ))}
        </div>
      ) : (
        <div className="month" data-testid="month">
          {WD_SHORT.map((w) => <div key={w} className="mh">{w}</div>)}
          {days.map((d) => (
            <div key={d} data-date={d} role="group" aria-label={dayLabel(d)} className={'md' + (parse(d).getMonth() !== month ? ' out' : '') + (isSat(d) ? ' sat' : '')}>
              <div className="dn"><span>{hebDay(d)} <small className="greg">{parse(d).getDate()}</small></span></div>
              {onDay(shown, d).map((it) => <BoardChip key={it.id} it={it} onOpen={onOpen} showSpec={tab === 'all'} />)}
            </div>
          ))}
        </div>
      )}
      </div>
      {footer && <NotFinal />}
      </div>
      {footer && <Legend />}
    </section>
  )
}

/** "שימי לב": הלוח עוד בתנועה. */
export function NotFinal() {
  return (
    <aside className="card not-final" data-testid="not-final" aria-label={B.notFinalTitle}>
      <b>{B.notFinalTitle}:</b> {B.notFinal}
    </aside>
  )
}

/** מקרא: סמל ושם לכל סוג (קריא גם בשחור-לבן), ומועד השלמה כללי בעדינות. */
export function Legend() {
  return (
    <div className="legend" role="group" aria-label={B.legendTitle} data-testid="legend">
      {Object.entries(EV_TYPES).map(([k, v]) => (
        <span key={k}><span className="tag lg-tag" data-type={k}><Icon name={typeIcon(k)} /> {v.label}</span></span>
      ))}
      <span><span className="tag lg-tag" data-lg="holiday"><Icon name="holiday" /> {B.legend.holiday}</span></span>
      <span><span className="tag lg-tag" data-kind="makeup_mine"><Icon name="makeup" /> {B.legend.makeupMine}</span></span>
      <span><span className="slot-chip soft lg-tag"><Icon name="makeup" /> {B.legend.makeupGeneral}</span></span>
      <span><span className="tag mark small-tag" data-tag="new">{B.tagNew}</span> {B.legend.isNew}</span>
      <span><span className="tag small-tag" data-tag="moved">{B.tagMoved}</span> {B.legend.moved}</span>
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
