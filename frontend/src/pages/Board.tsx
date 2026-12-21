import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { addDays, hebDay, iso, monthStart, parse, todayIso, WD_SHORT, WEEKDAYS, weekStart } from '../dates'
import { HDate, HPeriod } from '../components/HDate'
import MoveEventDialog from '../components/MoveEventDialog'
import { useBoardDrag, type MovePreview } from '../boardDrag'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EV_TYPES, Icon, LoadBar, Loading, PageHead, Seg, typeIcon, useToast } from '../ui'

// הלוח המרכזי לצוות (E5 #151): GET /api/calendar/central. התחום והסינון נעשים בשרת (החלטות 340–349)
type BEvent = components['schemas']['CentralEventOut']
type BoardData = components['schemas']['CentralOut']
const B = T.staffBoard

export default function Board() {
  const { me, has } = useAuth()
  const [sp] = useSearchParams()
  const nav = useNavigate()
  const [view, setView] = useState<'week' | 'month'>(me?.settings?.board_view || 'week')
  const [anchor, setAnchor] = useState(sp.get('date') || todayIso())
  const [scope, setScope] = useState<string>(has('coordinator') ? me?.settings?.board_filter || 'all' : 'all')
  const [type, setType] = useState('')
  const [group, setGroup] = useState('')
  const [owner, setOwner] = useState('')
  const [showLoad, setShowLoad] = useState(true)
  const base = useApi<any>('/basedata')
  // קישור עם תאריך (למשל מהפעמון) מזיז גם לוח שכבר פתוח. key: גם לחיצה חוזרת על אותו קישור
  const { key } = useLocation()
  const linkDate = sp.get('date')
  useEffect(() => { if (linkDate) setAnchor(linkDate) }, [linkDate, key])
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

  // U7 (#446): גרירת אירוע ליום אחר. הלוגיקה ב-boardDrag.ts, כאן רק החיבור לתאים ולכרטיסים
  const [moving, setMoving] = useState<{ e: BEvent; to: string; preview?: MovePreview } | null>(null)
  const isOff = useCallback((d: string) => parse(d).getDay() === 6 || !!data?.holidays.some((h) => h.date === d), [data])
  const drag = useBoardDrag({ isOff, onDrop: (e, to, preview) => setMoving({ e: e as BEvent, to, preview }) })
  const anyMovable = !!data?.events.some((e) => e.can_move)

  const move = (n: number) => {
    if (view === 'week') setAnchor(addDays(anchor, 7 * n))
    else { const d = parse(anchor); d.setMonth(d.getMonth() + n, 1); setAnchor(iso(d)) }
  }
  const canCreate = has('coordinator', 'secretary')
  const title = view === 'week'
    ? <>{T.staffBoard.week} <HPeriod from={start} to={addDays(start, 6)} /></>
    : <HPeriod from={anchor} to={anchor} month />

  const days = Array.from({ length: view === 'week' ? 7 : 42 }, (_, i) => addDays(start, i))
  const dayInfo = (d: string) => ({
    events: (data?.events || []).filter((e) => e.date === d).sort((a, b) => a.time.localeCompare(b.time)),
    slots: (data?.makeup_sessions || []).filter((s) => s.date === d),
    holiday: (data?.holidays || []).find((h) => h.date === d),
    sat: parse(d).getDay() === 6,
    load: data?.load?.[d] ?? { score: 0, level: 0 },
  })
  const loadCell = (x: ReturnType<typeof dayInfo>) => showLoad && (
    <span title={B.loadOf(x.load.score, B.loadLevels[x.load.level])}><LoadBar level={x.load.level} /></span>
  )

  return (
    <div>
      <PageHead title={B.title} sub={title}>
        <button className="btn" onClick={() => move(-1)}>{T.staffBoard.prev}</button>
        <button className="btn" onClick={() => setAnchor(todayIso())}>{T.staffBoard.today}</button>
        <button className="btn" onClick={() => move(1)}>{T.staffBoard.next}</button>
        <Seg value={view} onChange={setView} options={[['week', T.staffBoard.viewWeek], ['month', T.staffBoard.viewMonth]]} />
        <button className="btn" onClick={() => window.print()}><Icon name="print" /> {T.staffBoard.print}</button>
      </PageHead>

      <div className="row wrap no-print" style={{ marginBottom: 14 }}>
        {has('coordinator') && (
          <Seg value={scope} onChange={setScope} options={[['mine', B.scopeMine], ['my_students', B.scopeStudents], ['my_spec', B.scopeSpec], ['all', B.scopeAll]]} />
        )}
        <select aria-label={T.staffBoard.typeAria} value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">{B.allTypes}</option>
          {Object.entries(EV_TYPES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <select aria-label={T.staffBoard.groupAria} value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="">{B.allGroups}</option>
          <option value="institution:">{B.scopeAll}</option>
          {base.data?.home_classes.map((c: any) => <option key={'h' + c.id} value={`home_class:${c.id}`}>{c.name}</option>)}
          {base.data?.specializations.map((c: any) => <option key={'s' + c.id} value={`specialization:${c.id}`}>{c.name}</option>)}
        </select>
        <select aria-label={T.staffBoard.ownerAria} value={owner} onChange={(e) => setOwner(e.target.value)}>
          <option value="">{B.allOwners}</option>
          {base.data?.coordinators.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <label className="row" style={{ gap: 6 }}>
          <input type="checkbox" checked={showLoad} onChange={(e) => setShowLoad(e.target.checked)} /> {B.showLoad}
        </label>
      </div>

      {!data ? <Loading error={error} /> : view === 'week' ? (
        <div className="week" style={{ gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
          {days.map((d) => (
            <div key={'h' + d} className="dh"><b>{WEEKDAYS[parse(d).getDay()]}</b><span className="num"><HDate d={d} /></span></div>
          ))}
          {days.map((d) => {
            const x = dayInfo(d)
            const off = x.sat || !!x.holiday
            return (
              <div key={d} className={'day' + (off ? ' holiday' : '') + (d === todayIso() ? ' today' : '') + (canCreate && !off ? ' clickable' : '')}
                style={{ minHeight: 360 }}
                onClick={(e) => { if (canCreate && !off && e.target === e.currentTarget) nav(`/events/new?date=${d}`) }}
                {...drag.dropProps(d)}>
                {x.holiday && <div className="tag" style={{ alignSelf: 'flex-start' }}><Icon name="holiday" /> {x.holiday.name}</div>}
                {x.events.map((e) => <EvChip key={e.id} e={e} onClick={() => nav(`/events/${e.id}`)} drag={drag.draggableProps(e)} />)}
                {x.slots.map((s) => (
                  <button type="button" key={s.id} className="slot-chip" aria-label={slotName(s)} onClick={() => nav(`/slots/${s.id}`)} title={s.subjects.join(', ')}>
                    <Icon name="makeup" /> {B.makeup} {s.time} · <span className="num" title={B.students(s.students)}>{s.students}</span>
                  </button>
                ))}
                {!off && loadCell(x)}
              </div>
            )
          })}
        </div>
      ) : (
        <div className="month">
          {WD_SHORT.map((w) => <div key={w} className="mh">{w}</div>)}
          {days.map((d) => {
            const x = dayInfo(d)
            const out = parse(d).getMonth() !== parse(anchor).getMonth()
            return (
              <div key={d} className={'md' + (out ? ' out' : '') + (x.sat || x.holiday ? ' holiday' : '')}
                style={x.sat || x.holiday ? { background: '#d4d8cd' } : d === todayIso() ? { outline: '3px solid var(--marker)', outlineOffset: -3 } : undefined}
                onDoubleClick={() => canCreate && !x.sat && !x.holiday && nav(`/events/new?date=${d}`)}
                {...drag.dropProps(d)}>
                <div className="dn"><span>{hebDay(d)} <small className="greg">{parse(d).getDate()}</small></span>{x.holiday && <span className="faint">{x.holiday.name}</span>}</div>
                {x.events.slice(0, 4).map((e) => <EvChip key={e.id} e={e} compact onClick={() => nav(`/events/${e.id}`)} drag={drag.draggableProps(e)} />)}
                {x.events.length > 4 && <button className="btn sm ghost" onClick={() => { setAnchor(d); setView('week') }}>{B.more(x.events.length - 4)}</button>}
                {x.slots.map((s) => <button type="button" key={s.id} className="slot-chip" aria-label={slotName(s)} onClick={() => nav(`/slots/${s.id}`)} title={`${s.subjects.join(', ')} · ${B.students(s.students)}`}>{B.makeupShort} {s.time} · <span className="num">{s.students}</span></button>)}
                {!x.sat && !x.holiday && !out && loadCell(x)}
              </div>
            )
          })}
        </div>
      )}

      <div className="legend" style={{ marginTop: 14 }}>
        {Object.entries(EV_TYPES).map(([k, v]) => <span key={k}><i style={{ background: v.color }} />{v.label}</span>)}
        <span><i style={{ borderStyle: 'dashed' }} />{B.legendDraft}</span>
        <span><i style={{ background: 'var(--marker-soft)' }} />{B.legendPending}</span>
        <span><i style={{ background: 'var(--olive-soft)' }} />{B.legendMakeup}</span>
        {canCreate && <span>{view === 'week' ? B.createHintWeek : B.createHintMonth}</span>}
        {anyMovable && <span>{T.boardDrag.legend} ({T.boardDrag.keyHint})</span>}
      </div>
      <div className="sr-only" aria-live="polite" data-testid="drag-announce">{drag.announce}</div>
      {moving && (
        <MoveEventDialog e={moving.e} to={moving.to} preview={moving.preview} onClose={() => setMoving(null)}
          onMoved={() => { setMoving(null); drag.clear(); reload(); toast(T.boardDrag.moved) }} />
      )}
    </div>
  )
}

/** השם של מועד השלמה לקורא מסך: כולל המקצועות, שבתצוגה מופיעים רק ב-title (FIX73). */
const slotName = (s: BoardData['makeup_sessions'][number]) => [B.makeup, s.time, s.subjects.join(', '), B.students(s.students)].filter(Boolean).join(', ')

export function EvChip({ e, onClick, compact, drag }: { e: BEvent; onClick: () => void; compact?: boolean; drag?: ReturnType<ReturnType<typeof useBoardDrag>['draggableProps']> }) {
  return (
    <button {...drag} className={'ev ' + e.status} style={{ ['--c' as any]: EV_TYPES[e.type]?.color }} aria-label={[e.title, e.time, B.students(e.students_count), e.status_label, e.moved ? B.moved : null].filter(Boolean).join(', ')} onClick={onClick}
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
