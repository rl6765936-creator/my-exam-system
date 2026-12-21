import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { addDays, hebDate, hebDay, iso, monthStart, parse, todayIso, WD_SHORT, WEEKDAYS, weekStart } from '../dates'
import { HDate, HPeriod } from '../components/HDate'
import { DotsLegend, dotKindOf, MonthDots, StaffEmpty, StaffHead, StaffPanel, StaffRow, usePaged, DOT_COLORS, type DotKind, type MonthDay, type PanelTab } from '../components/StaffUI'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import MoveEventDialog from '../components/MoveEventDialog'
import { useBoardDrag, type MovePreview } from '../boardDrag'
import { T } from '../texts'
import { EV_TYPES, Icon, LoadBar, Loading, Seg, typeIcon, useToast } from '../ui'

// הלוח המרכזי לצוות (E5 #151): GET /api/calendar/central. התחום והסינון נעשים בשרת (החלטות 340–349).
// עיצוב סופי (V6): שבוע = לשוניות ימים בצד המלבן, חודש = נקודות צבע וקליק על יום לפרטים. כל התאריכים עבריים, לועזי בסוגריים.
type BEvent = components['schemas']['CentralEventOut']
type BoardData = components['schemas']['CentralOut']
type Slot = BoardData['makeup_sessions'][number]
const B = T.staffBoard

export default function Board() {
  const { me, has } = useAuth()
  const [sp] = useSearchParams()
  const nav = useNavigate()
  const [view, setView] = useState<'week' | 'month'>(me?.settings?.board_view || 'week')
  const [anchor, setAnchor] = useState(sp.get('date') || todayIso())
  // היום הנבחר: בשבוע הלשונית הפעילה, בחודש היום שנפתחו פרטיו (בחודש אין בחירה עד לחיצה)
  const [sel, setSel] = useState<string | null>(sp.get('date') || todayIso())
  const [scope, setScope] = useState<string>(has('coordinator') ? me?.settings?.board_filter || 'all' : 'all')
  const [type, setType] = useState('')
  const [group, setGroup] = useState('')
  const [owner, setOwner] = useState('')
  const [showLoad, setShowLoad] = useState(true)
  const base = useApi<any>('/basedata')
  // קישור עם תאריך (למשל מהפעמון) מזיז גם לוח שכבר פתוח. key: גם לחיצה חוזרת על אותו קישור
  const { key } = useLocation()
  const linkDate = sp.get('date')
  useEffect(() => { if (linkDate) { setAnchor(linkDate); setSel(linkDate) } }, [linkDate, key])
  // מהחיפוש המהיר (U6, #445): ?group=home_class:3 או ?owner=5 – הלוח מסונן לקבוצה או למרכזת, בכל המוסד
  const linkGroup = sp.get('group')
  const linkOwner = sp.get('owner')
  useEffect(() => {
    if (!linkGroup && !linkOwner) return
    setGroup(linkGroup || '')
    setOwner(linkOwner || '')
    setScope('all')
  }, [linkGroup, linkOwner, key])

  const start = view === 'week' ? weekStart(anchor) : weekStart(monthStart(anchor))
  const end = view === 'week' ? addDays(start, 6) : addDays(start, 41)
  const [gt, gid] = group ? group.split(':') : ['', '']
  const q = new URLSearchParams({ start, end, scope, with_load: String(showLoad) })
  if (type) q.set('type', type)
  if (gt) { q.set('group_type', gt); if (gid) q.set('group_id', gid) }
  if (owner) q.set('owner_id', owner)
  const { data, error, reload } = useApi<BoardData>(`/calendar/central?${q}`)
  const toast = useToast()

  // U7 (#446): גרירת אירוע ליום אחר. הלוגיקה ב-boardDrag.ts: שורת האירוע נגררת, ולשונית היום (שבוע) או תא היום (חודש) הם היעד
  const [moving, setMoving] = useState<{ e: BEvent; to: string; preview?: MovePreview } | null>(null)
  const isOff = useCallback((d: string) => parse(d).getDay() === 6 || !!data?.holidays.some((h) => h.date === d), [data])
  const drag = useBoardDrag({ isOff, onDrop: (e, to, preview) => setMoving({ e: e as BEvent, to, preview }) })
  const anyMovable = !!data?.events.some((e) => e.can_move)

  const move = (n: number) => {
    if (view === 'week') { const d = addDays(anchor, 7 * n); setAnchor(d); setSel(d) }
    else { const d = parse(anchor); d.setMonth(d.getMonth() + n, 1); setAnchor(iso(d)); setSel(null) }
  }
  const goToday = () => { setAnchor(todayIso()); setSel(view === 'week' ? todayIso() : null) }
  const switchView = (v: 'week' | 'month') => {
    setView(v)
    setSel(v === 'week' ? (sel ?? anchor) : null)
  }
  const canCreate = has('coordinator', 'secretary')

  const days = Array.from({ length: view === 'week' ? 7 : 42 }, (_, i) => addDays(start, i))
  const dayInfo = (d: string) => ({
    events: (data?.events || []).filter((e) => e.date === d).sort((a, b) => a.time.localeCompare(b.time)),
    slots: (data?.makeup_sessions || []).filter((s) => s.date === d),
    holiday: (data?.holidays || []).find((h) => h.date === d),
    sat: parse(d).getDay() === 6,
    load: data?.load?.[d] ?? { score: 0, level: 0 },
  })
  type Info = ReturnType<typeof dayInfo>
  const loadCell = (x: Info) => showLoad && (
    <span title={B.loadOf(x.load.score, B.loadLevels[x.load.level])}><LoadBar level={x.load.level} /></span>
  )

  const week = days.slice(0, 7)
  const activeDay = view === 'week' ? (sel && week.includes(sel) ? sel : week.includes(anchor) ? anchor : week[0]) : sel
  const tabs: PanelTab[] = week.map((d) => {
    const x = dayInfo(d)
    return {
      key: d,
      label: WEEKDAYS[parse(d).getDay()],
      sub: <>{hebDay(d)}{x.holiday && <> <span>{x.holiday.name}</span></>}</>,
      count: x.events.length + x.slots.length,
      props: drag.dropProps(d),
    }
  })
  const activeInfo = activeDay ? dayInfo(activeDay) : null
  const rows = activeInfo ? [
    ...activeInfo.events.map((e) => ({ k: 'e' + e.id, time: e.time, node: <EventRow key={'e' + e.id} e={e} onOpen={() => nav(`/events/${e.id}`)} drag={drag.draggableProps(e)} /> })),
    ...activeInfo.slots.map((s) => ({ k: 's' + s.id, time: s.time, node: <SlotRow key={'s' + s.id} s={s} onOpen={() => nav(`/slots/${s.id}`)} /> })),
  ] : []
  const paged = usePaged(rows, undefined, activeDay ?? '')

  const monthDays: MonthDay[] = view === 'month' ? days.map((d) => {
    const x = dayInfo(d)
    const dots: DotKind[] = [...x.events.map((e) => dotKindOf(e.type)), ...x.slots.map((): DotKind => 'makeup')]
    return {
      date: d, num: hebDay(d) === 'א׳' ? hebDate(d) : hebDay(d), name: hebDate(d), dots,
      items: [
        ...x.events.map((e) => ({ kind: dotKindOf(e.type), label: `${e.title}, ${e.time}`, onOpen: () => nav(`/events/${e.id}`) })),
        ...x.slots.map((s) => ({ kind: 'makeup' as DotKind, label: slotName(s), onOpen: () => nav(`/slots/${s.id}`) })),
      ],
      props: drag.dropProps(d), today: d === todayIso(), off: x.sat || !!x.holiday, out: parse(d).getMonth() !== parse(anchor).getMonth(), note: x.holiday?.name,
    }
  }) : []
  const selInfo = view === 'month' && sel ? dayInfo(sel) : null

  return (
    <div className="st-content st-board">
      <StaffHead title={B.title}>
        {canCreate && <button type="button" className="st-btn st-btn-yellow" onClick={() => nav(`/events/new${activeDay ? `?date=${activeDay}` : ''}`)}>{B.newEvent}</button>}
        <button type="button" className="st-btn" onClick={() => window.print()}><Icon name="print" /> {B.print}</button>
      </StaffHead>

      <div className="st-toolbar no-print">
        <button type="button" className="st-roundbtn" aria-label={B.prev} onClick={() => move(-1)}>›</button>
        <span className="st-period" aria-live="polite">
          {view === 'week' ? <HPeriod from={start} to={addDays(start, 6)} /> : <HPeriod from={anchor} to={anchor} month />}
        </span>
        <button type="button" className="st-roundbtn" aria-label={B.next} onClick={() => move(1)}>‹</button>
        <button type="button" className="st-btn st-btn-sm" onClick={goToday}>{B.today}</button>
        <Seg value={view} onChange={switchView} options={[['week', B.viewWeek], ['month', B.viewMonth]]} />
        {has('coordinator') && (
          <Seg value={scope} onChange={setScope} options={[['mine', B.scopeMine], ['my_students', B.scopeStudents], ['my_spec', B.scopeSpec], ['all', B.scopeAllMine]]} />
        )}
      </div>

      <details className="st-filters-more no-print">
        <summary>{B.moreFilters}</summary>
        <div>
          <select aria-label={B.typeAria} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">{B.allTypes}</option>
            {Object.entries(EV_TYPES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
          <select aria-label={B.groupAria} value={group} onChange={(e) => setGroup(e.target.value)}>
            <option value="">{B.allGroups}</option>
            <option value="institution:">{B.scopeAll}</option>
            {base.data?.home_classes.map((c: any) => <option key={'h' + c.id} value={`home_class:${c.id}`}>{c.name}</option>)}
            {base.data?.specializations.map((c: any) => <option key={'s' + c.id} value={`specialization:${c.id}`}>{c.name}</option>)}
          </select>
          <select aria-label={B.ownerAria} value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">{B.allOwners}</option>
            {base.data?.coordinators.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <label className="row" style={{ gap: 6 }}>
            <input type="checkbox" checked={showLoad} onChange={(e) => setShowLoad(e.target.checked)} /> {B.showLoad}
          </label>
        </div>
      </details>

      {!data ? <Loading error={error} /> : view === 'week' ? (
        <StaffPanel label={B.daysAria} tabs={tabs} activeTab={activeDay!} onTab={(d) => { setSel(d); setAnchor(d) }} pager={paged.pager}
          empty={<StaffEmpty title={B.emptyDay}>{canCreate && !activeInfo?.sat && !activeInfo?.holiday ? <button type="button" className="st-link" onClick={() => nav(`/events/new?date=${activeDay}`)}>{B.createHere}</button> : null}</StaffEmpty>}>
          {activeInfo && (
            <div className="st-panel-head">
              <b><HDate d={activeDay!} long /></b>
              <span>
                {activeInfo.holiday && <span className="st-chip st-chip-gray"><Icon name="holiday" /> {activeInfo.holiday.name}</span>}
                {!activeInfo.sat && !activeInfo.holiday && loadCell(activeInfo)}
              </span>
            </div>
          )}
          {paged.pageItems.length ? paged.pageItems.map((r) => r.node) : undefined}
        </StaffPanel>
      ) : (
        <>
          <DotsLegend />
          <MonthDots days={monthDays} weekdays={WD_SHORT} selected={sel} onSelect={setSel} label={B.monthAria} />
          {selInfo && sel && (
            <section className="st-day-box" aria-label={B.dayDetails}>
              <div className="st-day-box-h">
                <b><HDate d={sel} long /></b>
                <span className="st-actions" style={{ margin: 0 }}>
                  <button type="button" className="st-btn st-btn-sm" onClick={() => { setAnchor(sel); setView('week') }}>{B.openDay}</button>
                  {canCreate && !selInfo.sat && !selInfo.holiday && <button type="button" className="st-btn st-btn-sm st-btn-yellow" onClick={() => nav(`/events/new?date=${sel}`)}>{B.newEvent}</button>}
                </span>
              </div>
              {selInfo.holiday && <p className="st-sub">{selInfo.holiday.name}</p>}
              {!selInfo.events.length && !selInfo.slots.length ? <p className="st-sub">{B.emptyDay}</p> : (
                <ul>
                  {selInfo.events.map((e) => (
                    <li key={'e' + e.id}>
                      <i className="st-ldot" style={{ background: DOT_COLORS[dotKindOf(e.type)] }} />
                      <span className="num">{e.time}</span>
                      <button type="button" {...drag.draggableProps(e)} onClick={() => nav(`/events/${e.id}`)}>{e.title}</button>
                      <span className="st-sub" style={{ margin: 0 }}>{e.group}</span>
                    </li>
                  ))}
                  {selInfo.slots.map((s) => (
                    <li key={'s' + s.id}>
                      <i className="st-ldot" style={{ background: DOT_COLORS.makeup }} />
                      <span className="num">{s.time}</span>
                      <button type="button" aria-label={slotName(s)} onClick={() => nav(`/slots/${s.id}`)}>{B.makeup}</button>
                      <span className="st-sub" style={{ margin: 0 }}>{s.subjects.join(', ')}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
        </>
      )}
      {anyMovable && <p className="st-sub no-print">{T.boardDrag.legend} ({T.boardDrag.keyHint})</p>}
      <div className="sr-only" aria-live="polite" data-testid="drag-announce">{drag.announce}</div>
      {moving && (
        <MoveEventDialog e={moving.e} to={moving.to} preview={moving.preview} onClose={() => setMoving(null)}
          onMoved={() => { setMoving(null); drag.clear(); reload(); toast(T.boardDrag.moved) }} />
      )}
    </div>
  )
}

/** השם של מועד השלמה לקורא מסך: כולל המקצועות (FIX73). */
const slotName = (s: Slot) => [B.makeup, s.time, s.subjects.join(', '), B.students(s.students)].filter(Boolean).join(', ')

function EventRow({ e, onOpen, drag }: { e: BEvent; onOpen: () => void; drag?: Record<string, unknown> }) {
  const color = DOT_COLORS[dotKindOf(e.type)]
  return (
    <StaffRow onOpen={onOpen} hot={e.status === 'pending_approval'} rowProps={drag}
      label={[e.title, e.time, B.students(e.students_count), e.status_label, e.moved ? B.moved : null].filter(Boolean).join(', ')}
      name={<><i className="st-ldot" style={{ background: color, marginInlineEnd: 8 }} />{e.title}</>}
      sub={<>
        <span className="num">{e.time}</span>{' · '}
        <span>{e.group}{e.partial_class ? ` (${B.partialClass})` : ''}</span>{' · '}
        <span className="num">{e.students_count}</span>{' · '}
        <span>{e.owner.name}</span>
        {e.duration_minutes ? <>{' · '}<span>{B.minutes(e.duration_minutes)}</span></> : null}
      </>}
      chips={<>
        {e.status === 'pending_approval' && <span className="st-chip st-chip-yellow">{B.legendPending}</span>}
        {e.status === 'draft' && <span className="st-chip st-chip-gray">{B.legendDraft}</span>}
        {e.moved && <span className="st-chip">{B.moved}</span>}
      </>} />
  )
}

function SlotRow({ s, onOpen }: { s: Slot; onOpen: () => void }) {
  return (
    <StaffRow onOpen={onOpen} label={slotName(s)} title={s.subjects.join(', ')}
      name={<><i className="st-ldot" style={{ background: DOT_COLORS.makeup, marginInlineEnd: 8 }} />{`${B.makeup} ${s.time}`}</>}
      sub={<>{s.subjects.join(', ')}{s.subjects.length ? ' · ' : ''}<span className="num" title={B.students(s.students)}>{s.students}</span></>} />
  )
}

/** כפתור אירוע (תצוגה ישנה). נשאר לשימוש מסכים אחרים ולבדיקות הנגישות. */
export function EvChip({ e, onClick, compact }: { e: BEvent; onClick: () => void; compact?: boolean }) {
  return (
    <button className={'ev ' + e.status} style={{ ['--c' as any]: EV_TYPES[e.type]?.color }} aria-label={[e.title, e.time, B.students(e.students_count), e.status_label, e.moved ? B.moved : null].filter(Boolean).join(', ')} onClick={onClick}
      title={[e.title, e.group, e.partial_class ? B.partialClass : null, e.owner.name, e.duration_minutes ? B.minutes(e.duration_minutes) : null, B.students(e.students_count)].filter(Boolean).join(' · ')}>
      <div className="ev-t">
        <Icon name={e.status === 'pending_approval' ? 'clock' : typeIcon(e.type)} />
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: compact ? 'nowrap' : undefined }}>{e.title}</span>
        {e.moved && <Icon name="moved" />}
      </div>
      {!compact && <div className="ev-s">{e.time} · {e.group}{e.partial_class ? ` (${B.partialClass})` : ''} · <span className="num">{e.students_count}</span> · {e.owner.name}</div>}
    </button>
  )
}
