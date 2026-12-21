import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, del, post } from '../api'
import { useAuth } from '../auth'
import { dateTime, dayName, dueLabel, greg, hebDay, todayIso } from '../dates'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EV_TYPES, Empty, Icon, LoadBar, Loading, Phone, ReasonBox, typeIcon, useAct, useOnce } from '../ui'
import { HandledButton } from '../components/HandledButton'
import { EligibilityTable, type EligibilityRow } from '../components/EligibilityTable'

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

const TYPE_LABEL: Record<string, string> = T.coordinatorHome.typeLabels
const TYPE_ICON: Record<string, string> = {
  approval: 'approval', postpone: 'postpone', eligibility: 'eligibility', eligibility_in_person: 'eligibility', makeup_change: 'makeup',
  draft: 'draft', missing_form: 'form', import_clash: 'import_clash',
}
const INFO_GROUP: [string, string, (k: string) => boolean][] = [
  ['decisions', T.coordinatorHome.infoDecisions, (k) => k.startsWith('request_') || k.startsWith('approval') || k === 'back'],
  ['events', T.coordinatorHome.infoEvents, (k) => k.startsWith('event_') || k.startsWith('draft') || k === 'on_behalf' || k.startsWith('kodesh')],
  ['makeup', T.coordinatorHome.infoMakeup, (k) => k.includes('eligib') || k.includes('postpone') || k.includes('makeup') || k.includes('debt') || k.includes('membership')],
  ['notes', T.coordinatorHome.infoNotes, (k) => k.includes('note')],
]

export default function CoordinatorHome() {
  const { me, firstInYear, schoolYearName } = useAuth()
  const { data, error, reload } = useApi<Home>('/home/coordinator', { every: 120000 })
  const s = me?.settings || {}
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>(s.collapsed || {})
  const [full, setFull] = useState(false)
  if (!data) return <Loading error={error} />
  const urgentCount = data.actions.filter(isUrgent).length
  const upcoming = data.board.days.flatMap((d) => d.events.map((e) => ({ d: d.date, e })))
  const noSpec = me && me.specializations.length === 0 && !me.perms.includes('kodesh') && me.subjects.length === 0

  const Z = ({ n, title, extra, id, children }: { n: number; title: string; extra?: React.ReactNode; id: string; children: React.ReactNode }) => (
    <section className="zone">
      <div className="zone-head">
        <span className="idx">{n}</span>
        <h2 className="grow">{title}</h2>
        {extra}
        {n >= 3 && (
          <button className="btn sm ghost" onClick={() => setCollapsed({ ...collapsed, [id]: !collapsed[id] })}>
            {collapsed[id] ? T.coordinatorHome.expand : T.coordinatorHome.collapse}
          </button>
        )}
      </div>
      {!collapsed[id] && <div className="zone-body">{children}</div>}
    </section>
  )

  return (
    <div className="stack" style={{ marginTop: 0 }}>
      {firstInYear && <div className="banner"><Icon name="holiday" /> {T.coordinatorHome.newYear(schoolYearName)} <Link to="/coordinator/settings">{T.coordinatorSetup.yearReminder}</Link></div>}
      {noSpec && <div className="note">{T.coordinatorHome.noSpec}</div>}

      {/* לוח מחוונים: פתיחה, פעולות מהירות ומה שדורש טיפול; בצד אירועים קרובים, תמונת מצב ומצב כללי */}
      <div className="dash">
        <div className="dash-main">
          <div className="welcome">
            <div className="welcome-date"><HDate d={todayIso()} long /></div>
            <h1>{T.coordinatorHome.welcome(me?.full_name?.split(' ')[0])}</h1>
            <p>{data.actions.length
              ? <>{T.coordinatorHome.waitingPrefix} <b className="num">{data.actions.length}</b> {T.coordinatorHome.waitingItems}{urgentCount ? <>{T.coordinatorHome.waitingOfThem} <b className="num">{urgentCount}</b> {T.coordinatorHome.waitingUrgent}</> : null}.</>
              : T.coordinatorHome.nothingWaiting}</p>
          </div>

          <section className="dcard">
            <h2 className="dcard-h"><Icon name="clock" /> {T.coordinatorHome.quickTitle}</h2>
            <div className="quick-grid">
              <Link to="/events/new"><Icon name="plus" /><span>{T.coordinatorHome.quickNewEvent}</span></Link>
              <Link to="/approvals"><Icon name="approval" /><span>{T.coordinatorHome.quickApprovals}</span></Link>
              <Link to="/makeup-sessions"><Icon name="makeup" /><span>{T.coordinatorHome.quickMakeup}</span></Link>
              <Link to="/board"><Icon name="list" /><span>{T.coordinatorHome.quickBoard}</span></Link>
            </div>
          </section>

          <section className="dcard">
            <h2 className="dcard-h"><Icon name="list" /> {T.coordinatorHome.actionsTitle}
              <span className="grow" />
              {data.actions.length > 0 && <button className="link-btn" onClick={() => setFull(!full)}>{full ? T.coordinatorHome.hideAllActions : T.coordinatorHome.openAllActions}</button>}
            </h2>
            {data.unavailable ? <Empty>{T.coordinatorHome.unavailable}</Empty>
              : !data.actions.length ? <div className="dempty">{T.coordinatorHome.noTasks}</div>
              : full ? <ActionList groups={data.groups} sort={s.sort || 'urgency'} reload={reload} />
              : (
                <table className="dtable">
                  <tbody>
                    {data.actions.slice(0, 6).map((a) => {
                      const due = dueLabel(a.due_at)
                      return (
                        <tr key={a.type + a.id} onClick={() => setFull(true)}>
                          <td className="dt-title">{a.title}</td>
                          <td><span className="tag">{TYPE_LABEL[a.type] || a.type}</span></td>
                          <td className="dt-due">{isUrgent(a) ? <span className="tag bad">{T.coordinatorHome.urgent}</span> : due ? <span className="faint">{due.text}</span> : null}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
          </section>
        </div>

        <aside className="dash-side">
          <section className="dcard">
            <h2 className="dcard-h"><Icon name="exam" /> {T.coordinatorHome.upcomingTitle}</h2>
            {!upcoming.length && <div className="dempty">{T.coordinatorHome.noUpcoming}</div>}
            <ul className="upc">
              {upcoming.slice(0, 5).map(({ d, e }) => (
                <li key={e.id}>
                  <Link to={`/events/${e.id}`}>
                    <span className="upc-date"><b>{hebDay(d)}</b><small>{greg(d)}</small></span>
                    <span className="upc-body"><b>{e.title}</b><small>{dayName(d)} · {e.time} · {e.group}</small></span>
                  </Link>
                </li>
              ))}
            </ul>
            <Link to="/board" className="dcard-more">{T.coordinatorHome.toFullBoard}</Link>
          </section>

          <section className="dcard">
            <h2 className="dcard-h"><Icon name="file" /> {T.coordinatorHome.countersTitle}</h2>
            <ul className="stats">
              {data.counters.map((c) => (
                <li key={c.key}><Link to={c.link}><span>{c.label}</span><b className="num">{c.value}</b></Link></li>
              ))}
            </ul>
          </section>

          <section className={'dcard status' + (urgentCount ? ' warn' : '')}>
            <b>{urgentCount ? T.coordinatorHome.statusUrgent(urgentCount) : T.coordinatorHome.statusOk}</b>
            <span>{urgentCount ? T.coordinatorHome.statusUrgentHint : T.coordinatorHome.statusOkHint}</span>
          </section>
        </aside>
      </div>

      <div className="grid2" style={{ alignItems: 'start' }}>
        <InfoZone data={data} reload={reload} />
        <Z n={3} id="sent" title={T.coordinatorHome.sentTitle}>
          {!data.sent.length && <Empty>{T.coordinatorHome.noSent}</Empty>}
          {data.sent.map((r) => <SentRow key={r.id} r={r} reload={reload} />)}
        </Z>
      </div>
    </div>
  )
}

/** אזור 1: הבקשות הממתינות מקובצות לפי סוג. "לפי דחיפות" – הקבוצה עם הפריט הדחוף ביותר ראשונה; "לפי סוג" – סדר קבוע. */
export function ActionList({ groups, sort, reload }: { groups: ActionGroup[]; sort: string; reload: () => void }) {
  const [filter, setFilter] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const ordered = useMemo(() => (sort === 'type' ? [...groups].sort((a, b) => a.order - b.order) : groups), [groups, sort])
  const total = groups.reduce((n, g) => n + g.count, 0)
  if (!total) return <Empty>{T.coordinatorHome.noTasks}</Empty>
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
          <span className="faint">{T.coordinatorHome.filter}</span>
          <button className={'btn sm' + (!filter ? ' mark' : '')} onClick={() => setFilter(null)}>{T.coordinatorHome.all}</button>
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
        <button className="btn" style={{ marginTop: 10 }} onClick={() => setAll(true)}>{T.coordinatorHome.showAll(shownTotal)}</button>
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

  const [busy, once] = useOnce()
  const run = (f: () => Promise<any>, ok: string) => once(async () => {
    try {
      await f()
      setDone(ok)
      setTimeout(reload, 900)
    } catch (e: any) {
      // אם מישהי אחרת כבר טיפלה – מציגים את ההודעה של השרת ("כבר טופל על ידי ...")
      setDone(e.message)
      setTimeout(reload, 2500)
    }
  })
  const approve = () => {
    if (it.type === 'approval') return run(() => post(`/approvals/${it.id}/decide`, { decision: 'approved' }), T.coordinatorHome.approvedToast)
    if (it.type === 'postpone') return run(() => post(`/postpone/${it.id}/decide`, { approve: true }), T.coordinatorHome.postponeApproved)
    if (it.type === 'makeup_change') return run(() => post(`/makeup-requests/changes/${it.id}/decide`, { approve: true }), T.coordinatorHome.approvedToast)
  }
  const reject = (note: string) => {
    if (it.type === 'approval') return run(() => post(`/approvals/${it.id}/decide`, { decision: 'rejected', note }), T.coordinatorHome.rejectedToast)
    if (it.type === 'postpone') return run(() => post(`/postpone/${it.id}/decide`, { approve: false, note }), T.coordinatorHome.requestRejected)
    if (it.type === 'makeup_change') return run(() => post(`/makeup-requests/changes/${it.id}/decide`, { approve: false, note }), T.coordinatorHome.rejectedToast)
  }
  const publishDraft = () => once(async () => {
    const r = await act(() => post(`/events/${it.id}/publish`, {}))
    if (!r) return
    if (r.saved) { setDone(T.coordinatorHome.published); setTimeout(reload, 900) } else nav(`/events/${it.id}?publish=1`)
  })

  return (
    <div className={'item' + (urgent ? ' urgent' : '')}>
      <div className="ico" title={TYPE_LABEL[it.type]}><Icon name={TYPE_ICON[it.type]} /></div>
      <div>
        <div className="item-title">
          {it.link ? <Link to={it.link} style={{ color: 'inherit' }}>{it.title}</Link> : it.title}
        </div>
        {it.subtitle && <div className="item-sub">{it.subtitle}</div>}
        <div className="row wrap" style={{ gap: 6, marginTop: 4 }}>
          {it.urgent && <span className="tag hot">{T.coordinatorHome.urgent}</span>}
          {due && <span className={'tag' + (due.hot ? ' hot' : '')}><Icon name="clock" /> {due.text}</span>}
          {it.tag && <span className="tag mark">{it.tag}</span>}
          {it.for_name && <span className="tag ink">{T.coordinatorHome.onBehalf} {it.for_name}</span>}
          {it.data?.submitted_by_secretary && <span className="tag">{T.coordinatorHome.bySecretary}</span>}
          {it.data?.requester_phone && <Phone n={it.data.requester_phone} />}
        </div>
        {it.type === 'eligibility' && <EligibilityRows rows={it.data.rows} reload={reload} />}
        {rejecting && <ReasonBox label={T.coordinatorHome.rejectReason} sendText={T.coordinatorHome.reject} danger onCancel={() => setRejecting(false)} onSend={(t) => { setRejecting(false); reject(t) }} />}
        {done && <div className="note plain" style={{ marginTop: 6 }}>{done}</div>}
      </div>
      <div className="item-actions">
        {!done && !rejecting && (
          <>
            {it.actions.includes('approve') && it.type !== 'eligibility' && <button className="btn sm primary" disabled={busy} onClick={approve}>{T.coordinatorHome.approve}</button>}
            {it.actions.includes('reject') && it.type !== 'eligibility' && <button className="btn sm" disabled={busy} onClick={() => setRejecting(true)}>{T.coordinatorHome.reject}</button>}
            {it.actions.includes('details') && <Link className="btn sm ghost" to={it.link!}>{T.coordinatorHome.details}</Link>}
            {it.actions.includes('open') && <Link className="btn sm" to={it.link!}>{T.coordinatorHome.toList}</Link>}
            {it.actions.includes('upload') && <Link className="btn sm" to={it.link!}>{T.coordinatorHome.uploadForm}</Link>}
            {it.actions.includes('publish') && <button className="btn sm primary" disabled={busy} onClick={publishDraft}>{T.coordinatorHome.publish}</button>}
            {it.actions.includes('cancel') && it.type === 'draft' && (
              <button className="btn sm" disabled={busy} onClick={() => run(() => del(`/events/${it.id}`), T.coordinatorHome.draftCancelled)}>{T.coordinatorHome.cancel}</button>
            )}
            {it.actions.includes('move') && <Link className="btn sm" to={`${it.link}?change=1`}>{T.coordinatorHome.moveExam}</Link>}
            {it.actions.includes('keep') && (
              <button className="btn sm" disabled={busy} onClick={() => run(() => post(`/clashes/${it.id}/keep`), T.coordinatorHome.keptToast)}>{T.coordinatorHome.keep}</button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function EligibilityRows({ rows, reload }: { rows: EligibilityRow[]; reload: () => void }) {
  return <div style={{ marginTop: 8 }}><EligibilityTable rows={rows} onDone={() => setTimeout(reload, 900)} /></div>
}

function InfoZone({ data, reload }: { data: Home; reload: () => void }) {
  const [archive, setArchive] = useState<any[] | null>(null)
  const act = useAct()
  const groups = INFO_GROUP.map(([k, label, f]) => [k, label, data.info.filter((n) => f(n.kind))] as const)
  const rest = data.info.filter((n) => !INFO_GROUP.some(([, , f]) => f(n.kind)))
  const all = [...groups, ['other', T.coordinatorHome.infoOther, rest] as const].filter((g) => g[2].length)
  return (
    <section className="zone">
      <div className="zone-head">
        <span className="idx">2</span>
        <h2 className="grow">{T.coordinatorHome.infoTitle}</h2>
        {data.info.length > 0 && (
          <button className="btn sm" onClick={async () => { await act(() => post('/notifications/read-all')); reload() }}>{T.coordinatorHome.readAll}</button>
        )}
      </div>
      <div className="zone-body">
        {data.info.length > 0 ? (
          <p className="muted" style={{ marginTop: 0 }}>
            <span className="hl">{T.coordinatorHome.updatesCount(data.info.length)}</span> {data.info_since ? T.coordinatorHome.since(dateTime(data.info_since)) : T.coordinatorHome.sinceFirst}
          </p>
        ) : <Empty>{T.coordinatorHome.noUpdates}</Empty>}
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
            {items.length > 6 && <div className="faint">{T.coordinatorHome.more(items.length - 6)}</div>}
          </div>
        ))}
        <button className="btn sm ghost" onClick={async () => setArchive(archive ? null : (await api('/notifications?archive=true')).items)}>
          {archive ? T.coordinatorHome.hideArchive : T.coordinatorHome.showArchive}
        </button>
        {archive && (
          <div className="stack-sm" style={{ marginTop: 8 }}>
            {!archive.length && <Empty>{T.coordinatorHome.archiveEmpty}</Empty>}
            {archive.map((n) => (
              <div key={n.id} className="faint"><HDate at={n.created_at} /> · {n.title}</div>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

function SentRow({ r, reload }: { r: Home['sent'][number]; reload: () => void }) {
  const act = useAct()
  const [busy, once] = useOnce()
  const due = dueLabel(r.due_at)
  return (
    <div style={{ padding: '8px 0', borderBottom: '1.5px solid var(--rule)' }}>
      <div className="row spread top">
        <div>
          <b>{r.kind}: <Link to={`/events/${r.event_id}`}>{r.title}</Link></b>
          <div className="faint">{T.coordinatorHome.forDate} <HDate d={r.target} long /></div>
        </div>
        <div className="row">
          {r.urgent && <span className="tag hot">{T.coordinatorHome.urgent}</span>}
          {due && <span className={'tag' + (due.hot ? ' hot' : '')}>{due.text}</span>}
        </div>
      </div>
      <div className="stack-sm" style={{ marginTop: 6 }}>
        {r.approvers.map((a) => (
          <div key={a.name} className="row" style={{ fontSize: 16 }}>
            <span className={'tag ' + (a.status === T.coordinatorHome.approvedStatus ? 'ok' : 'mark')}>{a.status}</span>
            <span>{a.name}{a.substitute ? T.coordinatorHome.substitute(a.substitute) : ''}</span>
            <Phone n={a.phone} />
          </div>
        ))}
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <button className="btn sm" disabled={busy} onClick={() => once(async () => { if (await act(() => post(`/approvals/${r.id}/cancel`), T.coordinatorHome.requestCancelled)) reload() })}>{T.coordinatorHome.cancelRequest}</button>
        <Link className="btn sm ghost" to={`/events/${r.event_id}?change=1`}>{T.coordinatorHome.altDate}</Link>
      </div>
    </div>
  )
}

export function MiniBoard({ days }: { days: Day[] }) {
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
              title={d.holiday ? d.holiday : T.coordinatorHome.emptyDayHint}
              style={{ minHeight: 170 }}
            >
              <div className="row spread" style={{ fontSize: 14, pointerEvents: 'none' }}>
                <b style={{ fontFamily: 'var(--head)', fontWeight: 400, fontSize: 16 }}>{dayName(d.date)}</b>
                <span className="num"><HDate d={d.date} /></span>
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
                <button type="button" key={s.id} className="slot-chip" onClick={() => nav(`/slots/${s.id}`)}>
                  <Icon name="makeup" /> {T.coordinatorHome.makeup} {s.time} · <span className="num">{s.count}</span> {T.coordinatorHome.examinees}
                </button>
              ))}
              {!d.holiday && <LoadBar level={d.level} />}
            </div>
          </div>
        ))}
      </div>
      <div className="legend" style={{ marginTop: 10 }}>
        <span><i style={{ background: 'repeating-linear-gradient(135deg, transparent 0 3px, rgba(168,56,42,.4) 3px 5px)' }} />{T.coordinatorHome.legendBlocked}</span>
        <span><i style={{ background: '#d4d8cd' }} />{T.coordinatorHome.legendHoliday}</span>
        <span><i style={{ borderStyle: 'dashed' }} />{T.coordinatorHome.legendDraft}</span>
        <span><i style={{ background: 'var(--marker-soft)' }} />{T.coordinatorHome.legendPending}</span>
        <span><i style={{ background: 'var(--olive-soft)', borderStyle: 'dashed' }} />{T.coordinatorHome.legendMakeup}</span>
        <span>{T.coordinatorHome.legendLoad}</span>
      </div>
    </>
  )
}
