import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { addDays, hebDate, iso, MONTHS, monthStart, parse, short, todayIso, WD_SHORT, WEEKDAYS, weekStart } from '../dates'
import { useApi } from '../hooks'
import { EV_TYPES, Icon, LoadBar, Loading, PageHead, Seg, typeIcon } from '../ui'

type BEvent = { id: number; type: string; title: string; date: string; time: string; group: string; group_type: string; group_id: number | null; status: string; students_count: number; owner: { name: string }; color?: string; moved: boolean; blocked_before: number; fixed: boolean }
type BoardData = {
  events: BEvent[]
  makeup_slots: { id: number; date: string; time: string; status: string; subjects: string[]; students: number }[]
  holidays: { date: string; name: string; type: string }[]
  load: Record<string, number> | null
}

export default function Board() {
  const { me, has } = useAuth()
  const [sp] = useSearchParams()
  const nav = useNavigate()
  const [view, setView] = useState<'week' | 'month'>(me?.settings?.board_view || 'week')
  const [anchor, setAnchor] = useState(sp.get('date') || todayIso())
  const [scope, setScope] = useState<string>(has('coordinator') ? me?.settings?.board_filter || 'all' : 'all')
  const [type, setType] = useState('')
  const [group, setGroup] = useState('')
  const base = useApi<any>('/basedata')

  const start = view === 'week' ? weekStart(anchor) : weekStart(monthStart(anchor))
  const end = view === 'week' ? addDays(start, 6) : addDays(start, 41)
  const [gt, gid] = group ? group.split(':') : ['', '']
  const q = new URLSearchParams({ start, end, scope, with_load: 'true' })
  if (type) q.set('type', type)
  if (gt) { q.set('group_type', gt); if (gid) q.set('group_id', gid) }
  const { data, error } = useApi<BoardData>(`/board?${q}`)

  const move = (n: number) => {
    if (view === 'week') setAnchor(addDays(anchor, 7 * n))
    else { const d = parse(anchor); d.setMonth(d.getMonth() + n, 1); setAnchor(iso(d)) }
  }
  const canCreate = has('coordinator', 'secretary')
  const title = view === 'week'
    ? `שבוע ${short(start)}–${short(addDays(start, 6))}`
    : `${MONTHS[parse(anchor).getMonth()]} ${parse(anchor).getFullYear()}`

  const days = Array.from({ length: view === 'week' ? 7 : 42 }, (_, i) => addDays(start, i))
  const dayInfo = (d: string) => ({
    events: (data?.events || []).filter((e) => e.date === d).sort((a, b) => a.time.localeCompare(b.time)),
    slots: (data?.makeup_slots || []).filter((s) => s.date === d),
    holiday: (data?.holidays || []).find((h) => h.date === d),
    sat: parse(d).getDay() === 6,
    level: data?.load?.[d] ?? 0,
  })

  return (
    <div>
      <PageHead title="לוח מרכזי" sub={<>{title} · {hebDate(start)}</>}>
        <button className="btn" onClick={() => move(-1)}>הקודם</button>
        <button className="btn" onClick={() => setAnchor(todayIso())}>היום</button>
        <button className="btn" onClick={() => move(1)}>הבא</button>
        <Seg value={view} onChange={setView} options={[['week', 'שבועי'], ['month', 'חודשי']]} />
        <button className="btn" onClick={() => window.print()}><Icon name="print" /> הדפסה</button>
      </PageHead>

      <div className="row wrap no-print" style={{ marginBottom: 14 }}>
        {has('coordinator') && (
          <Seg value={scope} onChange={setScope} options={[['my_students', 'התלמידות שלי'], ['my_spec', 'ההתמחות שלי'], ['all', 'כל המוסד']]} />
        )}
        <select value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">כל הסוגים</option>
          {Object.entries(EV_TYPES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <select value={group} onChange={(e) => setGroup(e.target.value)}>
          <option value="">כל הקבוצות</option>
          <option value="institution:">כל המוסד</option>
          {base.data?.home_classes.map((c: any) => <option key={'h' + c.id} value={`home_class:${c.id}`}>{c.name}</option>)}
          {base.data?.specializations.map((c: any) => <option key={'s' + c.id} value={`specialization:${c.id}`}>{c.name}</option>)}
        </select>
      </div>

      {!data ? <Loading error={error} /> : view === 'week' ? (
        <div className="week" style={{ gridTemplateColumns: 'repeat(7, minmax(0, 1fr))' }}>
          {days.map((d) => {
            const x = dayInfo(d)
            return (
              <div key={'h' + d} className="dh"><b>{WEEKDAYS[parse(d).getDay()]}</b><span className="num">{short(d)}</span></div>
            )
          })}
          {days.map((d) => {
            const x = dayInfo(d)
            const off = x.sat || !!x.holiday
            return (
              <div key={d} className={'day' + (off ? ' holiday' : '') + (d === todayIso() ? ' today' : '') + (canCreate && !off ? ' clickable' : '')}
                style={{ minHeight: 360 }}
                onClick={(e) => { if (canCreate && !off && e.target === e.currentTarget) nav(`/events/new?date=${d}`) }}>
                <div className="faint" style={{ pointerEvents: 'none' }}>{hebDate(d)}</div>
                {x.holiday && <div className="tag" style={{ alignSelf: 'flex-start' }}><Icon name="holiday" /> {x.holiday.name}</div>}
                {x.events.map((e) => <EvChip key={e.id} e={e} onClick={() => nav(`/events/${e.id}`)} />)}
                {x.slots.map((s) => (
                  <div key={s.id} className="slot-chip" onClick={() => nav(`/slots/${s.id}`)} title={s.subjects.join(', ')}>
                    <Icon name="makeup" /> מועד השלמה {s.time} · <span className="num">{s.students}</span>
                  </div>
                ))}
                {!off && <LoadBar level={x.level} />}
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
                onDoubleClick={() => canCreate && !x.sat && !x.holiday && nav(`/events/new?date=${d}`)}>
                <div className="dn"><span>{parse(d).getDate()}</span>{x.holiday && <span className="faint">{x.holiday.name}</span>}</div>
                {x.events.slice(0, 4).map((e) => <EvChip key={e.id} e={e} compact onClick={() => nav(`/events/${e.id}`)} />)}
                {x.events.length > 4 && <button className="btn sm ghost" onClick={() => { setAnchor(d); setView('week') }}>ועוד {x.events.length - 4}</button>}
                {x.slots.map((s) => <div key={s.id} className="slot-chip" onClick={() => nav(`/slots/${s.id}`)}>השלמה {s.time}</div>)}
                {!x.sat && !x.holiday && !out && <LoadBar level={x.level} />}
              </div>
            )
          })}
        </div>
      )}

      <div className="legend" style={{ marginTop: 14 }}>
        {Object.entries(EV_TYPES).map(([k, v]) => <span key={k}><i style={{ background: v.color }} />{v.label}</span>)}
        <span><i style={{ borderStyle: 'dashed' }} />מועד לא סופי (רק שלך)</span>
        <span><i style={{ background: 'var(--marker-soft)' }} />ממתין לאישור</span>
        <span><i style={{ background: 'var(--olive-soft)' }} />מועד השלמה</span>
        {canCreate && <span>{view === 'week' ? 'לחיצה' : 'לחיצה כפולה'} על יום ריק פותחת אירוע חדש</span>}
      </div>
    </div>
  )
}

export function EvChip({ e, onClick, compact }: { e: BEvent; onClick: () => void; compact?: boolean }) {
  return (
    <button className={'ev ' + e.status} style={{ ['--c' as any]: EV_TYPES[e.type]?.color }} onClick={onClick}
      title={`${e.title} · ${e.group} · ${e.owner?.name}`}>
      <div className="ev-t">
        <Icon name={e.status === 'pending_approval' ? 'clock' : typeIcon(e.type)} />
        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: compact ? 'nowrap' : undefined }}>{e.title}</span>
        {e.moved && <Icon name="moved" />}
      </div>
      {!compact && <div className="ev-s">{e.time} · {e.group} · <span className="num">{e.students_count}</span> · {e.owner?.name}</div>}
    </button>
  )
}
