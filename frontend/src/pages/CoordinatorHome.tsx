import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, del, post } from '../api'
import { useAuth } from '../auth'
import { dateTime, dayName, dueLabel, long, short, todayIso } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EV_TYPES, Empty, Icon, LoadBar, Loading, Phone, ReasonBox, typeIcon, useAct } from '../ui'
import { HandledButton } from '../components/HandledButton'

type Action = {
  type: string; id: number; title: string; subtitle?: string; urgent: boolean; due_at?: string; link?: string
  actions: string[]; data: any; for_name?: string; created_at: string; tag?: string
}
/** קבוצת בקשות ממתינות מסוג אחד (ספק אחד בשרת), עם מונה. הקבוצות מגיעות מהשרת כשהדחופות ראשונות. */
export type ActionGroup = { type: string; label: string; order: number; count: number; urgent_count: number; items: Action[] }
type Home = {
  actions: Action[]
  groups: ActionGroup[]
  info: { id: number; kind: string; title: string; body?: string; link?: string; created_at: string; needs_action?: boolean; handled_at?: string | null }[]
  info_since: string | null
  sent: { id: number; event_id: number; title: string; kind: string; target: string; urgent: boolean; due_at: string; approvers: { name: string; phone?: string; status: string; substitute?: string }[] }[]
  board: { days: Day[] }
  counters: { key: string; label: string; value: number; link: string }[]
  unavailable: boolean
}
type Day = {
  date: string; school_day: boolean; holiday: string | null; blocked: boolean; level: number
  events: { id: number; title: string; type: string; time: string; status: string; group: string; color?: string; students: number; moved: boolean }[]
  makeup_slots: { id: number; time: string; count: number }[]
}

/** דחופה: מסומנת כדחופה בשרת, או שהמועד שלה בתוך 24 שעות. */
export const isUrgent = (it: Pick<Action, 'urgent' | 'due_at'>) =>
  it.urgent || (!!it.due_at && new Date(it.due_at).getTime() - Date.now() < 24 * 3600000)

const TYPE_LABEL: Record<string, string> = {
  approval: 'אישור התנגשות', postpone: 'בקשת דחייה', list: 'רשימת נוכחות', eligibility: 'זכאות להשלמה',
  exception: 'חריגה', draft: 'מועד לא סופי', missing_form: 'טופס השלמה', import_clash: 'התנגשות מהלוח המיובא',
}
const TYPE_ICON: Record<string, string> = {
  approval: 'approval', postpone: 'postpone', list: 'list', eligibility: 'eligibility', exception: 'exception',
  draft: 'draft', missing_form: 'form', import_clash: 'import_clash',
}
const INFO_GROUP: [string, string, (k: string) => boolean][] = [
  ['decisions', 'החלטות על בקשות שלי', (k) => k.startsWith('request_') || k.startsWith('approval') || k === 'back'],
  ['events', 'שינויים באירועים', (k) => k.startsWith('event_') || k.startsWith('draft') || k === 'on_behalf' || k.startsWith('kodesh')],
  ['makeup', 'השלמות ותלמידות', (k) => k.includes('eligib') || k.includes('postpone') || k.includes('makeup') || k.includes('debt') || k.includes('membership')],
  ['notes', 'הערות הנהלה', (k) => k.includes('note')],
]

export default function CoordinatorHome() {
  const { me, firstInYear } = useAuth()
  const { data, error, reload } = useApi<Home>('/home/coordinator', { every: 120000 })
  const s = me?.settings || {}
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(s.collapsed || {})
  if (!data) return <Loading error={error} />
  const noSpec = me && me.specializations.length === 0 && !me.perms.includes('kodesh') && me.subjects.length === 0

  const Z = ({ n, title, extra, id, children }: { n: number; title: string; extra?: React.ReactNode; id: string; children: React.ReactNode }) => (
    <section className="zone">
      <div className="zone-head">
        <span className="idx">{n}</span>
        <h2 className="grow">{title}</h2>
        {extra}
        {n >= 3 && (
          <button className="btn sm ghost" onClick={() => setCollapsed({ ...collapsed, [id]: !collapsed[id] })}>
            {collapsed[id] ? 'פתיחה' : 'קיפול'}
          </button>
        )}
      </div>
      {!collapsed[id] && <div className="zone-body">{children}</div>}
    </section>
  )

  return (
    <div className="stack" style={{ marginTop: 0 }}>
      {firstInYear && <div className="banner"><Icon name="holiday" /> ברוכה הבאה לשנת תשפ"ז</div>}
      {noSpec && <div className="note">עדיין לא שויכת לך התמחות. פני למנהלת המערכת</div>}

      <Z n={1} id="actions" title="דורש טיפול ממך" extra={<span className="tag ink num">{data.actions.length}</span>}>
        {data.unavailable ? (
          <Empty>את מסומנת כלא זמינה. כל הבקשות מגיעות כרגע למחליפה.</Empty>
        ) : (
          <ActionList groups={data.groups} sort={s.sort || 'urgency'} reload={reload} />
        )}
      </Z>

      <div className="grid2" style={{ alignItems: 'start' }}>
        <InfoZone data={data} reload={reload} />
        <Z n={3} id="sent" title="בקשות ששלחתי">
          {!data.sent.length && <Empty>אין בקשות פתוחות</Empty>}
          {data.sent.map((r) => <SentRow key={r.id} r={r} reload={reload} />)}
        </Z>
      </div>

      <Z n={4} id="board" title={`${(data.board.days.filter((d) => d.school_day).length)} ימי הלימודים הקרובים`}
        extra={<Link to="/board" className="btn sm">ללוח המלא</Link>}>
        <MiniBoard days={data.board.days} />
      </Z>

      <Z n={5} id="counters" title="תמונת מצב">
        <div className="grid3" style={{ gridTemplateColumns: 'repeat(4, 1fr)' }}>
          {data.counters.map((c) => (
            <Link key={c.key} to={c.link} className={'counter' + (c.value ? '' : ' zero')}>
              <b>{c.value}</b>
              <span>{c.label}</span>
            </Link>
          ))}
        </div>
      </Z>
    </div>
  )
}

/** אזור 1: הבקשות הממתינות מקובצות לפי סוג. "לפי דחיפות" – הקבוצה עם הפריט הדחוף ביותר ראשונה; "לפי סוג" – סדר קבוע. */
export function ActionList({ groups, sort, reload }: { groups: ActionGroup[]; sort: string; reload: () => void }) {
  const [filter, setFilter] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const ordered = useMemo(() => (sort === 'type' ? [...groups].sort((a, b) => a.order - b.order) : groups), [groups, sort])
  const total = groups.reduce((n, g) => n + g.count, 0)
  if (!total) return <Empty>אין כרגע משימות שמחכות לך</Empty>
  const shownGroups = filter ? ordered.filter((g) => g.type === filter) : ordered
  const shownTotal = shownGroups.reduce((n, g) => n + g.count, 0)
  // כל הדחופות מכל הקבוצות מוצגות תמיד; מגבלת ה-10 חלה רק על השאר, לפי סדר הקבוצות. הסדר בתוך קבוצה – כפי שהגיע מהשרת.
  let left = all ? Infinity : 10
  const visible = shownGroups.map((g) => g.items.filter((it) => isUrgent(it) || left-- > 0))
  const shownCount = visible.reduce((n, items) => n + items.length, 0)
  return (
    <>
      {groups.length > 1 && (
        <div className="row wrap" style={{ marginBottom: 6 }}>
          <span className="faint">סינון:</span>
          <button className={'btn sm' + (!filter ? ' mark' : '')} onClick={() => setFilter(null)}>הכול</button>
          {ordered.map((g) => (
            <button key={g.type} className={'btn sm' + (filter === g.type ? ' mark' : '')} onClick={() => setFilter(g.type)}>
              <Icon name={TYPE_ICON[g.type] || 'list'} /> {TYPE_LABEL[g.type] || g.label} <span className="num">({g.count})</span>
            </button>
          ))}
        </div>
      )}
      {shownGroups.map((g, i) => {
        const items = visible[i]
        if (!items.length) return null
        return (
          <div key={g.type} className="action-group" data-type={g.type}>
            <h3 className="row" style={{ fontSize: 17, margin: '12px 0 4px' }}>
              <Icon name={TYPE_ICON[g.type] || 'list'} />
              <span>{TYPE_LABEL[g.type] || g.label}</span>
              <span className="tag ink num">{g.count}</span>
              {g.urgent_count > 0 && <span className="tag hot">{T.home.urgentCount(g.urgent_count)}</span>}
            </h3>
            {items.map((it) => <ActionItem key={it.type + it.id} it={it} reload={reload} />)}
          </div>
        )
      })}
      {!all && shownCount < shownTotal && (
        <button className="btn" style={{ marginTop: 10 }} onClick={() => setAll(true)}>הצג הכול ({shownTotal})</button>
      )}
    </>
  )
}

function ActionItem({ it, reload }: { it: Action; reload: () => void }) {
  const act = useAct()
  const nav = useNavigate()
  const [rejecting, setRejecting] = useState(false)
  const [done, setDone] = useState<string | null>(null)
  const due = dueLabel(it.due_at)
  const urgent = isUrgent(it)

  const run = async (f: () => Promise<any>, ok: string) => {
    try {
      await f()
      setDone(ok)
      setTimeout(reload, 900)
    } catch (e: any) {
      // אם מישהי אחרת כבר טיפלה – מציגים את ההודעה של השרת ("כבר טופל על ידי ...")
      setDone(e.message)
      setTimeout(reload, 2500)
    }
  }
  const approve = () => {
    if (it.type === 'approval') return run(() => post(`/approvals/${it.id}/decide`, { decision: 'approved' }), 'אושר')
    if (it.type === 'postpone') return run(() => post(`/postpone/${it.id}/decide`, { approve: true }), 'הדחייה אושרה')
    if (it.type === 'exception') return run(() => post(`/exceptions/${it.id}/decide`, { approve: true }), 'החריגה אושרה')
  }
  const reject = (note: string) => {
    if (it.type === 'approval') return run(() => post(`/approvals/${it.id}/decide`, { decision: 'rejected', note }), 'נדחה')
    if (it.type === 'postpone') return run(() => post(`/postpone/${it.id}/decide`, { approve: false, note }), 'הבקשה נדחתה')
    if (it.type === 'exception') return run(() => post(`/exceptions/${it.id}/decide`, { approve: false, note }), 'החריגה נדחתה')
  }
  const publishDraft = async () => {
    const r = await act(() => post(`/events/${it.id}/publish`, {}))
    if (!r) return
    if (r.saved) { setDone('פורסם'); setTimeout(reload, 900) } else nav(`/events/${it.id}?publish=1`)
  }

  return (
    <div className={'item' + (urgent ? ' urgent' : '')}>
      <div className="ico" title={TYPE_LABEL[it.type]}><Icon name={TYPE_ICON[it.type]} /></div>
      <div>
        <div className="item-title">
          {it.link ? <Link to={it.link} style={{ color: 'inherit' }}>{it.title}</Link> : it.title}
        </div>
        {it.subtitle && <div className="item-sub">{it.subtitle}</div>}
        <div className="row wrap" style={{ gap: 6, marginTop: 4 }}>
          {it.urgent && <span className="tag hot">דחוף</span>}
          {due && <span className={'tag' + (due.hot ? ' hot' : '')}><Icon name="clock" /> {due.text}</span>}
          {it.tag && <span className="tag mark">{it.tag}</span>}
          {it.for_name && <span className="tag ink">בשם {it.for_name}</span>}
          {it.data?.submitted_by_secretary && <span className="tag">הוגש על ידי המזכירות</span>}
          {it.data?.requester_phone && <Phone n={it.data.requester_phone} />}
        </div>
        {it.type === 'eligibility' && <EligibilityRows rows={it.data.rows} reload={reload} />}
        {rejecting && <ReasonBox label="סיבת הדחייה (חובה)" sendText="דחייה" danger onCancel={() => setRejecting(false)} onSend={(t) => { setRejecting(false); reject(t) }} />}
        {done && <div className="note plain" style={{ marginTop: 6 }}>{done}</div>}
      </div>
      <div className="item-actions">
        {!done && !rejecting && (
          <>
            {it.actions.includes('approve') && it.type !== 'eligibility' && <button className="btn sm primary" onClick={approve}>אישור</button>}
            {it.actions.includes('reject') && it.type !== 'eligibility' && <button className="btn sm" onClick={() => setRejecting(true)}>דחייה</button>}
            {it.actions.includes('details') && <Link className="btn sm ghost" to={it.link!}>פרטים</Link>}
            {it.actions.includes('open') && <Link className="btn sm" to={it.link!}>לרשימה</Link>}
            {it.actions.includes('upload') && <Link className="btn sm" to={it.link!}>העלאת טופס</Link>}
            {it.actions.includes('publish') && <button className="btn sm primary" onClick={publishDraft}>לאשר ולפרסם</button>}
            {it.actions.includes('cancel') && it.type === 'draft' && (
              <button className="btn sm" onClick={() => run(() => del(`/events/${it.id}`), 'המועד הלא סופי בוטל')}>ביטול</button>
            )}
            {it.actions.includes('move') && <Link className="btn sm" to={`${it.link}?change=1`}>הזז מבחן</Link>}
            {it.actions.includes('keep') && (
              <button className="btn sm" onClick={() => run(() => post(`/clashes/${it.id}/keep`), 'נשאר כך')}>השאר כך</button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function EligibilityRows({ rows, reload }: { rows: any[]; reload: () => void }) {
  const act = useAct()
  const [rej, setRej] = useState<number | null>(null)
  const [gone, setGone] = useState<number[]>([])
  const decide = async (ids: number[], approve: boolean, note?: string) => {
    const r = await act(() => post('/eligibility/decide', { ids, approve, note }), approve ? 'הזכאות אושרה' : 'הבקשה נדחתה')
    if (r) { setGone([...gone, ...ids]); setTimeout(reload, 900) }
  }
  const left = rows.filter((r) => !gone.includes(r.id))
  return (
    <div style={{ marginTop: 8 }}>
      <table className="t">
        <thead><tr><th>תלמידה</th><th>מבחן</th><th>סיבה</th><th>ניסיון</th><th /></tr></thead>
        <tbody>
          {left.map((r) => (
            <tr key={r.id}>
              <td>{r.student}</td>
              <td>{r.event}</td>
              <td>{{ absent: 'נעדרה', failed: 'לא עברה', postponed: 'דחייה מאושרת' }[r.reason as string]}</td>
              <td className="num">{r.attempt}{r.previous?.length ? ` (קודם: ${r.previous.join(', ')})` : ''}</td>
              <td style={{ whiteSpace: 'nowrap' }}>
                {rej === r.id ? (
                  <ReasonBox label="סיבה (לא מוצגת לתלמידה)" danger sendText="דחייה" onCancel={() => setRej(null)} onSend={(t) => { setRej(null); decide([r.id], false, t) }} />
                ) : (
                  <>
                    <button className="btn sm primary" onClick={() => decide([r.id], true)}>אישור</button>{' '}
                    <button className="btn sm" onClick={() => setRej(r.id)}>דחייה</button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {left.length > 1 && (
        <button className="btn sm mark" style={{ marginTop: 8 }} onClick={() => decide(left.map((r) => r.id), true)}>אישור הכול ({left.length})</button>
      )}
    </div>
  )
}

function InfoZone({ data, reload }: { data: Home; reload: () => void }) {
  const [archive, setArchive] = useState<any[] | null>(null)
  const act = useAct()
  const groups = INFO_GROUP.map(([k, label, f]) => [k, label, data.info.filter((n) => f(n.kind))] as const)
  const rest = data.info.filter((n) => !INFO_GROUP.some(([, , f]) => f(n.kind)))
  const all = [...groups, ['other', 'עוד עדכונים', rest] as const].filter((g) => g[2].length)
  return (
    <section className="zone">
      <div className="zone-head">
        <span className="idx">2</span>
        <h2 className="grow">לידיעתך</h2>
        {data.info.length > 0 && (
          <button className="btn sm" onClick={async () => { await act(() => post('/notifications/read-all')); reload() }}>קראתי הכול</button>
        )}
      </div>
      <div className="zone-body">
        {data.info.length > 0 ? (
          <p className="muted" style={{ marginTop: 0 }}>
            <span className="hl">{data.info.length} עדכונים</span> {data.info_since ? `מאז ${dateTime(data.info_since)}` : 'מאז הכניסה הראשונה'}
          </p>
        ) : <Empty>אין עדכונים חדשים</Empty>}
        {all.map(([k, label, items]) => (
          <div key={k} style={{ marginBottom: 12 }}>
            <h3 style={{ fontSize: 17 }}>{label} <span className="num faint">({items.length})</span></h3>
            {items.slice(0, 6).map((n) => (
              <div key={n.id} style={{ padding: '5px 0', borderBottom: '1px solid var(--rule)' }}>
                <div className="row spread top">
                  {n.link && n.link !== '/' ? <Link to={n.link}>{n.title}</Link> : <span>{n.title}</span>}
                  <HandledButton id={n.id} needsAction={n.needs_action} handledAt={n.handled_at} onDone={reload} />
                </div>
                {n.body && <div className="faint" style={{ whiteSpace: 'pre-line' }}>{n.body}</div>}
              </div>
            ))}
            {items.length > 6 && <div className="faint">ועוד {items.length - 6}</div>}
          </div>
        ))}
        <button className="btn sm ghost" onClick={async () => setArchive(archive ? null : (await api('/notifications?archive=true')).items)}>
          {archive ? 'הסתרת הארכיון' : 'ארכיון 30 יום'}
        </button>
        {archive && (
          <div className="stack-sm" style={{ marginTop: 8 }}>
            {!archive.length && <Empty>הארכיון ריק</Empty>}
            {archive.map((n) => (
              <div key={n.id} className="faint">{dateTime(n.created_at)} · {n.title}</div>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

function SentRow({ r, reload }: { r: Home['sent'][number]; reload: () => void }) {
  const act = useAct()
  const due = dueLabel(r.due_at)
  return (
    <div style={{ padding: '8px 0', borderBottom: '1.5px solid var(--rule)' }}>
      <div className="row spread top">
        <div>
          <b>{r.kind}: <Link to={`/events/${r.event_id}`}>{r.title}</Link></b>
          <div className="faint">לתאריך {long(r.target)}</div>
        </div>
        <div className="row">
          {r.urgent && <span className="tag hot">דחוף</span>}
          {due && <span className={'tag' + (due.hot ? ' hot' : '')}>{due.text}</span>}
        </div>
      </div>
      <div className="stack-sm" style={{ marginTop: 6 }}>
        {r.approvers.map((a) => (
          <div key={a.name} className="row" style={{ fontSize: 16 }}>
            <span className={'tag ' + (a.status === 'אישרה' ? 'ok' : 'mark')}>{a.status}</span>
            <span>{a.name}{a.substitute ? ` (מחליפה: ${a.substitute})` : ''}</span>
            <Phone n={a.phone} />
          </div>
        ))}
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <button className="btn sm" onClick={async () => { if (await act(() => post(`/approvals/${r.id}/cancel`), 'הבקשה בוטלה')) reload() }}>ביטול הבקשה</button>
        <Link className="btn sm ghost" to={`/events/${r.event_id}?change=1`}>תאריך חלופי</Link>
      </div>
    </div>
  )
}

function MiniBoard({ days }: { days: Day[] }) {
  const nav = useNavigate()
  const shown = days.filter((d) => d.school_day || d.holiday)
  const t = todayIso()
  return (
    <>
      <div className="week" style={{ gridTemplateColumns: `repeat(${shown.length > 12 ? 10 : shown.length}, minmax(0, 1fr))` }}>
        {shown.slice(0, 20).map((d) => (
          <div key={d.date} style={{ display: 'contents' }}>
            <div
              className={'day' + (d.blocked ? ' blocked' : '') + (d.holiday ? ' holiday' : '') + (d.date === t ? ' today' : '') + (!d.holiday ? ' clickable' : '')}
              onClick={(e) => { if (!d.holiday && e.target === e.currentTarget) nav(`/events/new?date=${d.date}`) }}
              title={d.holiday ? d.holiday : 'לחיצה על יום ריק פותחת אירוע חדש'}
              style={{ minHeight: 170 }}
            >
              <div className="row spread" style={{ fontSize: 14, pointerEvents: 'none' }}>
                <b style={{ fontFamily: 'var(--head)', fontWeight: 400, fontSize: 16 }}>{dayName(d.date)}</b>
                <span className="num">{short(d.date)}</span>
              </div>
              {d.holiday && <div className="faint">{d.holiday}</div>}
              {d.events.map((e) => (
                <button key={e.id} className={'ev ' + e.status} style={{ ['--c' as any]: e.color || EV_TYPES[e.type]?.color }} onClick={() => nav(`/events/${e.id}`)}>
                  <div className="ev-t">
                    <Icon name={e.status === 'pending_approval' ? 'clock' : typeIcon(e.type)} />
                    <span>{e.title}</span>
                  </div>
                  <div className="ev-s">{e.time} · {e.group} · <span className="num">{e.students}</span></div>
                </button>
              ))}
              {d.makeup_slots.map((s) => (
                <div key={s.id} className="slot-chip" onClick={() => nav(`/slots/${s.id}`)}>
                  <Icon name="makeup" /> השלמה {s.time} · <span className="num">{s.count}</span> נבחנות
                </div>
              ))}
              {!d.holiday && <LoadBar level={d.level} />}
            </div>
          </div>
        ))}
      </div>
      <div className="legend" style={{ marginTop: 10 }}>
        <span><i style={{ background: 'repeating-linear-gradient(135deg, transparent 0 3px, rgba(168,56,42,.4) 3px 5px)' }} />יום חסום</span>
        <span><i style={{ background: '#d4d8cd' }} />חופשה / חג</span>
        <span><i style={{ borderStyle: 'dashed' }} />מועד לא סופי</span>
        <span><i style={{ background: 'var(--marker-soft)' }} />ממתין לאישור</span>
        <span><i style={{ background: 'var(--olive-soft)', borderStyle: 'dashed' }} />מועד השלמה</span>
        <span>פס תחתון = עומס היום</span>
      </div>
    </>
  )
}
