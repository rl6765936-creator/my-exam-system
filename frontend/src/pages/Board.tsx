import { useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { addDays, hebDay, iso, monthStart, parse, todayIso, WD_SHORT, WEEKDAYS, weekStart } from '../dates'
import { HDate, HPeriod } from '../components/HDate'
import type { components } from '../generated/api-schema'
import { useApi } from '../hooks'
import { T } from '../texts'
import { StaffHead } from '../components/StaffUI'
import { EV_TYPES, Icon, LoadBar, Loading, Seg } from '../ui'
import '../design-staff-reports.css'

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
  const [openDays, setOpenDays] = useState<string[]>([])
  const base = useApi<any>('/basedata')
  // קישור עם תאריך (למשל מהפעמון) מזיז גם לוח שכבר פתוח. key: גם לחיצה חוזרת על אותו קישור
  const { key } = useLocation()
  const linkDate = sp.get('date')
  useEffect(() => { if (linkDate) setAnchor(linkDate) }, [linkDate, key])

  const start = view === 'week' ? weekStart(anchor) : weekStart(monthStart(anchor))
  const end = view === 'week' ? addDays(start, 6) : addDays(start, 41)
  const [gt, gid] = group ? group.split(':') : ['', '']
  const q = new URLSearchParams({ start, end, scope, with_load: String(showLoad) })
  if (type) q.set('type', type)
  if (gt) { q.set('group_type', gt); if (gid) q.set('group_id', gid) }
  if (owner) q.set('owner_id', owner)
  const { data, error } = useApi<BoardData>(`/calendar/central?${q}`)

  const move = (n: number) => {
    if (view === 'week') setAnchor(addDays(anchor, 7 * n))
    else { const d = parse(anchor); d.setMonth(d.getMonth() + n, 1); setAnchor(iso(d)) }
  }
  const canCreate = has('coordinator', 'secretary')
  const scopeName: Record<string, string> = { mine: B.scopeMine, my_students: B.scopeStudents, my_spec: B.scopeSpec, all: B.scopeAll }
  const viewSummary = (scopeName[scope] || B.scopeAll) + (type || group || owner ? ` · ${B.filtered}` : '')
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
    <div className="sr-board">
      <StaffHead title={B.title} sub={<span className="sr-period">{title}</span>} />

      <div className="sr-bar no-print">
        <Seg value={view} onChange={setView} options={[['week', T.staffBoard.viewWeek], ['month', T.staffBoard.viewMonth]]} />
        <button className="sr-round" aria-label={T.staffBoard.prev} title={T.staffBoard.prev} onClick={() => move(-1)}>›</button>
        <button className="sr-round" aria-label={T.staffBoard.next} title={T.staffBoard.next} onClick={() => move(1)}>‹</button>
        <button className="st-btn st-btn-sm" onClick={() => setAnchor(todayIso())}>{T.staffBoard.today}</button>
        <details className="sr-menu">
          <summary>{B.display}: {viewSummary}</summary>
          <div className="sr-menu-pop" role="group" aria-label={T.staffReports.boardFiltersAria}>
            {has('coordinator') && (
              <Seg value={scope} onChange={setScope} options={[['mine', B.scopeMine], ['my_students', B.scopeStudents], ['my_spec', B.scopeSpec], ['all', B.scopeAll]]} />
            )}
            <select className="st-input" aria-label={T.staffBoard.typeAria} value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">{B.allTypes}</option>
              {Object.entries(EV_TYPES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
            <select className="st-input" aria-label={T.staffBoard.groupAria} value={group} onChange={(e) => setGroup(e.target.value)}>
              <option value="">{B.allGroups}</option>
              <option value="institution:">{B.scopeAll}</option>
              {base.data?.home_classes.map((c: any) => <option key={'h' + c.id} value={`home_class:${c.id}`}>{c.name}</option>)}
              {base.data?.specializations.map((c: any) => <option key={'s' + c.id} value={`specialization:${c.id}`}>{c.name}</option>)}
            </select>
            <select className="st-input" aria-label={T.staffBoard.ownerAria} value={owner} onChange={(e) => setOwner(e.target.value)}>
              <option value="">{B.allOwners}</option>
              {base.data?.coordinators.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <label className="sr-check">
              <input type="checkbox" checked={showLoad} onChange={(e) => setShowLoad(e.target.checked)} /> {B.showLoad}
            </label>
          </div>
        </details>
        <button className="st-btn st-btn-sm" onClick={() => window.print()}><Icon name="print" /> {T.staffBoard.print}</button>
      </div>

      {!data ? <Loading error={error} /> : view === 'week' ? (
        <div className="week" style={{ gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
          {days.map((d) => {
            const x = dayInfo(d)
            const off = x.sat || !!x.holiday
            const all = openDays.includes(d)
            const shown = all ? x.events : x.events.slice(0, 2)
            return (
              <div key={d} className={'dcol' + (d === todayIso() ? ' today' : '') + (off ? ' off' : '')}>
                <div className="dh"><b>{WEEKDAYS[parse(d).getDay()]}{d === todayIso() ? ` · ${B.todayShort}` : ''}</b><span className="num"><HDate d={d} /></span></div>
                <div className={'day' + (off ? ' holiday' : '') + (d === todayIso() ? ' today' : '') + (canCreate && !off ? ' clickable' : '')}
                  onClick={(e) => { if (canCreate && !off && e.target === e.currentTarget) nav(`/events/new?date=${d}`) }}>
                  {x.holiday && <div className="tag" style={{ alignSelf: 'flex-start' }}><Icon name="holiday" /> {x.holiday.name}</div>}
                  {shown.map((e) => <EvChip key={e.id} e={e} onClick={() => nav(`/events/${e.id}`)} />)}
                  {x.events.length > 2 && (
                    <button type="button" className="st-link sr-more" aria-expanded={all} onClick={() => setOpenDays(all ? openDays.filter((v) => v !== d) : [...openDays, d])}>
                      {all ? B.fewer : `+${x.events.length - 2} ${B.moreWord}`}
                    </button>
                  )}
                  {x.slots.map((s) => (
                    <button type="button" key={s.id} className="slot-chip" aria-label={slotName(s)} onClick={() => nav(`/slots/${s.id}`)} title={s.subjects.join(', ')}>
                      {B.makeup} {s.time} · <span className="num" title={B.students(s.students)}>{s.students}</span>
                    </button>
                  ))}
                  {!off && loadCell(x)}
                </div>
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
                data-today={d === todayIso() ? 'true' : undefined}
                onDoubleClick={() => canCreate && !x.sat && !x.holiday && nav(`/events/new?date=${d}`)}>
                <div className="dn"><span>{hebDay(d)} <small className="greg">{parse(d).getDate()}</small></span>{x.holiday && <span className="faint">{x.holiday.name}</span>}</div>
                {x.events.slice(0, 4).map((e) => <EvChip key={e.id} e={e} compact onClick={() => nav(`/events/${e.id}`)} />)}
                {x.events.length > 4 && <button className="st-link" onClick={() => { setAnchor(d); setView('week') }}>{B.more(x.events.length - 4)}</button>}
                {x.slots.map((s) => <button type="button" key={s.id} className="slot-chip" aria-label={slotName(s)} onClick={() => nav(`/slots/${s.id}`)} title={`${s.subjects.join(', ')} · ${B.students(s.students)}`}>{B.makeupShort} {s.time} · <span className="num">{s.students}</span></button>)}
                {!x.sat && !x.holiday && !out && loadCell(x)}
              </div>
            )
          })}
        </div>
      )}

      <details className="sr-legend">
        <summary>{B.legendTitle}</summary>
        <div className="legend">
          {Object.entries(EV_TYPES).map(([k, v]) => <span key={k}><i style={{ background: v.color }} />{v.label}</span>)}
          <span><i style={{ borderStyle: 'dashed' }} />{B.legendDraft}</span>
          <span><i style={{ background: 'var(--marker-soft)' }} />{B.legendPending}</span>
          <span><i style={{ background: 'var(--olive-soft)' }} />{B.legendMakeup}</span>
          {canCreate && <span>{view === 'week' ? B.createHintWeek : B.createHintMonth}</span>}
        </div>
      </details>
    </div>
  )
}

/** השם של מועד השלמה לקורא מסך: כולל המקצועות, שבתצוגה מופיעים רק ב-title (FIX73). */
const slotName = (s: BoardData['makeup_sessions'][number]) => [B.makeup, s.time, s.subjects.join(', '), B.students(s.students)].filter(Boolean).join(', ')

export function EvChip({ e, onClick, compact }: { e: BEvent; onClick: () => void; compact?: boolean }) {
  return (
    <button className={'ev ' + e.status} style={{ ['--c' as any]: EV_TYPES[e.type]?.color }} aria-label={[e.title, e.time, B.students(e.students_count), e.status_label, e.moved ? B.moved : null].filter(Boolean).join(', ')} onClick={onClick}
      title={[e.title, e.group, e.partial_class ? B.partialClass : null, e.owner.name, e.duration_minutes ? B.minutes(e.duration_minutes) : null, B.students(e.students_count)].filter(Boolean).join(' · ')}>
      <div className="ev-t">
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: compact ? 'nowrap' : undefined }}>{e.title}</span>
        {e.moved && <Icon name="moved" />}
      </div>
      {!compact && <div className="ev-s">{e.time} · {e.group}{e.partial_class ? ` (${B.partialClass})` : ''}</div>}
    </button>
  )
}
