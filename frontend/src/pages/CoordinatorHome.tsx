import { useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, del, post } from '../api'
import { useAuth } from '../auth'
import { addDays, dateTime, dayName, dueLabel, todayIso } from '../dates'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { EV_TYPES, EXAM_TYPES, Empty, Icon, LoadBar, Loading, Phone, ReasonBox, typeIcon, useAct, useOnce } from '../ui'
import { HandledButton } from '../components/HandledButton'
import { StaffHead, StaffHomeCards } from '../components/StaffUI'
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
  const [sp] = useSearchParams()
  const s = me?.settings || {}
  if (!data) return <Loading error={error} />
  const urgentCount = data.actions.filter(isUrgent).length
  const noSpec = me && me.specializations.length === 0 && !me.perms.includes('kodesh') && me.subjects.length === 0

  const CH = T.coordinatorHome
  const pendingN = data.actions.length
  // "מבחנים השבוע": מבחנים (פנימיים וחיצוניים) ב-7 הימים הקרובים מתוך לוח הבית
  const today = todayIso()
  const weekEnd = addDays(today, 6)
  const examsWeek = data.board.days.filter((d) => d.date >= today && d.date <= weekEnd)
    .reduce((n, d) => n + d.events.filter((e) => EXAM_TYPES.includes(e.type)).length, 0)
  const debts = data.counters.find((c) => c.key === 'debts')?.value ?? 0
  const requestsView = sp.get('view') === 'requests'

  return (
    <div className="st-home">
      {firstInYear && <div className="banner"><Icon name="holiday" /> {CH.newYear(schoolYearName)} <Link to="/coordinator/settings">{T.coordinatorSetup.yearReminder}</Link></div>}
      {noSpec && <div className="note">{CH.noSpec}</div>}

      <StaffHead title={CH.welcome(me?.full_name?.split(' ')[0])}
        sub={<><HDate d={todayIso()} long /> · {CH.whatToday}</>}>
        <Link className="st-btn st-btn-yellow" to="/events/new">{CH.quickNewEvent}</Link>
      </StaffHead>

      <StaffHomeCards cards={[
        { key: 'requests', label: CH.cards.requests, value: pendingN, caption: urgentCount ? `${CH.cards.requestsCap} · ${CH.waitingOfThem.replace(/^, /, '')} ${urgentCount} ${CH.waitingUrgent}` : CH.cards.requestsCap, cta: CH.cards.requestsGo, to: '/approvals', hot: pendingN > 0 },
        { key: 'exams', label: CH.cards.exams, value: examsWeek, caption: CH.cards.examsCap, cta: CH.cards.examsGo, to: '/board' },
        { key: 'makeups', label: CH.cards.makeups, value: debts, caption: CH.cards.makeupsCap, cta: CH.cards.makeupsGo, to: '/coordinator/debts' },
      ]} />
      <p className="st-home-note">{CH.updatesLine(data.info.length)}</p>
      {!requestsView && <p className="st-home-note"><Link className="st-link" to="/home?view=requests">{CH.allPending}</Link></p>}

      {requestsView && <RequestsSection data={data} sort={s.sort || 'urgency'} reload={reload} />}
    </div>
  )
}

/** רשימת הבקשות המלאה, שמסך הבקשות (02, /approvals) מכסה רק בקשות אישור; דחיות, שינויי השלמה וטיוטות נשארות כאן, ונפתחות מהקישור מתחת לכרטיסים. */
function RequestsSection({ data, sort, reload }: { data: Home; sort: string; reload: () => void }) {
  const CH = T.coordinatorHome
  return (
    <div className="st-section">
      <section aria-labelledby="st-home-actions">
        <h2 className="st-section-h" id="st-home-actions">{CH.actionsTitle} <Link className="st-link" to="/home">{CH.hideAllActions}</Link></h2>
        {data.unavailable ? <Empty>{CH.unavailable}</Empty> : <ActionList groups={data.groups} sort={sort} reload={reload} />}
      </section>
      <div className="st-more-list st-more-bars">
        <More title={CH.infoTitle} count={data.info.length} caption={CH.infoCaption}>
          <InfoZone data={data} reload={reload} />
        </More>
        <More title={CH.sentTitle} count={data.sent.length} caption={CH.sentCaption}>
          {!data.sent.length && <Empty>{CH.noSent}</Empty>}
          {data.sent.map((r) => <SentRow key={r.id} r={r} reload={reload} />)}
        </More>
      </div>
    </div>
  )
}

/** אזור משני סגור כברירת מחדל: שורה אחת שקטה עם מונה, נפתחת ל"עוד" */
function More({ title, count, caption, children }: { title: string; count?: number; caption?: string; children: React.ReactNode }) {
  return (
    <details className="st-more">
      <summary><span>{title}</span>{count !== undefined && <span className="st-more-n num">{count}</span>}</summary>
      <div className="st-more-body">
        {caption && <p className="st-more-cap">{caption}</p>}
        {children}
      </div>
    </details>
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
    <div>
      {data.info.length > 0 && (
        <div style={{ marginBottom: 10 }}><button className="btn sm" onClick={async () => { await act(() => post('/notifications/read-all')); reload() }}>{T.coordinatorHome.readAll}</button></div>
      )}
      <div>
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
    </div>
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
