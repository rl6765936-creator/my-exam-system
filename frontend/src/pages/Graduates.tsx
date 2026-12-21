import { useState } from 'react'
import { patch, post } from '../api'
import { HDate } from '../components/HDate'
import { long } from '../dates'
import { useApi } from '../hooks'
import { Field, Loading, Modal, useAct, useToast } from '../ui'
import { Chip, StaffEmpty, StaffHead, StaffPager, StatTiles, usePaged } from '../components/StaffUI'
import '../design-staff-students.css'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { GradAssign } from './Debts'
import { DayDialog, onBehalfApi } from './student/StudentMakeups'

const G = T.graduates

export type GraduateRow = {
  id: number; full_name: string; national_id: string; home_class: string | null; phone: string | null; email: string | null
  grad_status: 'no_cert' | 'waiting_cert' | 'got_cert' | null; grad_status_label: string; remaining: number
  grad_since: string | null; stop_reminders: boolean
}

/** רשימת הבוגרות (044, 047): פרטי קשר, מצב התעודה, חובות פתוחים ופעולות. */
export function GraduatesTable({ rows, onEdit, onDebts, onCert }: {
  rows: GraduateRow[]; onEdit: (g: GraduateRow) => void; onDebts: (g: GraduateRow) => void; onCert: (g: GraduateRow) => void
}) {
  const { pageItems, pager } = usePaged(rows)
  if (!rows.length) return <StaffEmpty title={G.empty} />
  return (
    <>
    <div className="sx-table-wrap">
      <table className="st-table">
        <thead><tr><th>{G.colName}</th><th>{G.colId}</th><th>{G.colClass}</th><th>{G.colContact}</th><th>{G.colState}</th><th>{G.colOpen}</th><th>{G.colSince}</th><th /></tr></thead>
        <tbody>{pageItems.map((g) => (
          <tr key={g.id} className={g.grad_status === 'waiting_cert' && g.remaining === 0 ? 'st-hot' : undefined}>
            <td><b className="sx-nowrap">{g.full_name}</b>{g.stop_reminders && <span className="sx-sub">{G.noReminders}</span>}</td>
            <td><span className="sx-id">{maskNationalId(g.national_id)}</span></td><td>{g.home_class}</td>
            <td><span className="st-num" dir="ltr">{g.phone}</span><span className="sx-sub" dir="ltr">{g.email}</span></td>
            <td><Chip tone={g.grad_status === 'got_cert' ? 'green' : g.grad_status === 'waiting_cert' ? 'yellow' : 'gray'}>{g.grad_status_label}</Chip></td>
            <td className="st-num">{g.remaining}</td><td>{g.grad_since && <HDate d={g.grad_since} long />}</td>
            <td className="st-cell-actions">
              {g.grad_status === 'waiting_cert' && g.remaining === 0 && <button type="button" className="st-btn st-btn-sm st-btn-primary" onClick={() => onCert(g)}>{G.gotCert}</button>}
              <button type="button" className="st-link" onClick={() => onDebts(g)}>{G.debts}</button>
              <button type="button" className="st-link st-link-muted" onClick={() => onEdit(g)}>{G.edit}</button>
            </td>
          </tr>
        ))}</tbody>
      </table>
    </div>
    <StaffPager {...pager} />
    </>
  )
}

/** עריכת טלפון, מייל והפסקת תזכורות (עסקי §7.1.9 #2). */
export function EditGraduate({ g, onClose, onSaved }: { g: GraduateRow; onClose: () => void; onSaved: () => void }) {
  const act = useAct()
  const [f, setF] = useState({ phone: g.phone ?? '', email: g.email ?? '', stop_reminders: g.stop_reminders })
  return (
    <Modal title={G.editTitle(g.full_name)} onClose={onClose}>
      <div className="stack-sm">
        <Field label={G.phone}><input type="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
        <Field label={G.email}><input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <label className="check"><input type="checkbox" checked={f.stop_reminders} onChange={(e) => setF({ ...f, stop_reminders: e.target.checked })} />{G.stopReminders}</label>
        <div className="row">
          <button className="btn sm primary" onClick={async () => { if (await act(() => patch(`/graduates/${g.id}`, f), G.saved)) onSaved() }}>{G.save}</button>
          <button className="btn sm ghost" onClick={onClose}>{G.cancel}</button>
        </div>
      </div>
    </Modal>
  )
}

/** החובות של בוגרת ורישום להשלמה (045): פתיחת בקשה בשמה, ואחרי אישור הזכאות – בחירת יום ושיבוץ בפעולה אחת. */
function GraduateDebts({ g, onClose }: { g: GraduateRow; onClose: () => void }) {
  const { data, error, reload } = useApi<any[]>(`/graduates/${g.id}/debts`)
  const [onBehalf, setOnBehalf] = useState<any>(null)
  const [assign, setAssign] = useState<any>(null)
  const dp = usePaged(data ?? [])
  return (
    <Modal title={G.debtsTitle(g.full_name)} onClose={onClose} wide>
      <div className="stack-sm">
        <p className="sx-hint">{G.debtsHint}</p>
        {!data ? <Loading error={error} /> : !data.length ? <StaffEmpty title={G.noDebts} /> : (
          <div className="sx-table-wrap">
            <table className="st-table">
              <thead><tr><th>{G.colExam}</th><th>{G.colDebtState}</th><th>{G.colRequest}</th><th /></tr></thead>
              <tbody>{dp.pageItems.map((d) => (
                <tr key={d.id}>
                  <td>{d.event}<span className="sx-sub">{d.subject} · <HDate d={d.event_date} /></span></td>
                  <td>{d.status_label}</td>
                  <td>{d.active_request ? <>{d.active_request.status_label}{d.active_request.slot && <span className="sx-sub"><HDate d={d.active_request.slot.date} /> {d.active_request.slot.time}</span>}</> : '—'}</td>
                  <td className="st-cell-actions">
                    {!d.active_request && ['open', 'in_progress'].includes(d.status) && <button type="button" className="st-btn st-btn-sm" onClick={() => setOnBehalf(d)}>{G.openRequest}</button>}
                    {d.active_request?.status === 'awaiting_session_choice' && <button type="button" className="st-btn st-btn-sm st-btn-yellow" onClick={() => setAssign(d)}>{G.assign}</button>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
            <StaffPager {...dp.pager} />
          </div>
        )}
      </div>
      {onBehalf && (
        <DayDialog card={{ id: onBehalf.id, subject: onBehalf.subject || onBehalf.event, next_action: 'request' }} mode="request"
          api={onBehalfApi(onBehalf.id)} onClose={() => { setOnBehalf(null); reload() }} />
      )}
      {assign && <GradAssign d={assign} onClose={() => { setAssign(null); reload() }} />}
    </Modal>
  )
}

export default function Graduates() {
  const act = useAct()
  const toast = useToast()
  const X = T.staffStudents
  const [tab, setTab] = useState<'list' | 'transition' | 'reminders'>('list')
  const list = useApi<GraduateRow[]>('/graduates')
  const sugg = useApi<any[]>(tab === 'transition' ? '/graduates/suggested' : null)
  const rem = useApi<any[]>(tab === 'reminders' ? '/graduates/reminders' : null)
  const [sel, setSel] = useState<number[]>([])
  const [editing, setEditing] = useState<GraduateRow | null>(null)
  const [debtsOf, setDebtsOf] = useState<GraduateRow | null>(null)
  const sp = usePaged(sugg.data ?? [])
  const rp = usePaged(rem.data ?? [])
  const rows = list.data ?? []
  const pct = (n: number) => (rows.length ? Math.round((n / rows.length) * 100) : 0)
  const waiting = rows.filter((g) => g.grad_status === 'waiting_cert').length
  const got = rows.filter((g) => g.grad_status === 'got_cert').length
  const withDebts = rows.filter((g) => g.remaining > 0).length
  return (
    <div>
      <StaffHead title={G.title} sub={G.sub} />
      <div className="st-filters sx-filters" role="group" aria-label={X.viewLabel}>
        {([['list', G.tabList], ['transition', G.tabTransition], ['reminders', G.tabReminders]] as ['list' | 'transition' | 'reminders', string][]).map(([k, l]) => (
          <button key={k} type="button" className={'st-filter' + (tab === k ? ' st-filter-on' : '')} aria-pressed={tab === k} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {tab === 'list' && (!list.data ? <Loading error={list.error} /> : (
        <>
          <StatTiles tiles={[
            { key: 'grads-total', value: rows.length, label: X.tileGradTotal, pct: 100, color: 'var(--d-blue)' },
            { key: 'grads-waiting', value: waiting, label: X.tileWaiting, pct: pct(waiting), color: 'var(--d-yellow)' },
            { key: 'grads-got', value: got, label: X.tileGotCert, pct: pct(got), color: 'var(--st-dot-green)' },
            { key: 'grads-debts', value: withDebts, label: X.tileWithDebts, pct: pct(withDebts), color: 'var(--d-red)' },
          ]} />
          <GraduatesTable rows={list.data} onEdit={setEditing} onDebts={setDebtsOf}
            onCert={async (g) => { if (await act(() => post(`/graduates/${g.id}/certificate`), G.certMarked)) list.reload() }} />
        </>
      ))}
      {tab === 'transition' && (!sugg.data ? <Loading error={sugg.error} /> : (
        <>
          <div className="sx-bar">
            <p className="sx-hint" style={{ margin: 0, flex: 1 }}>{G.transitionHint}</p>
            <button type="button" className="st-btn st-btn-primary" disabled={!sel.length} onClick={async () => {
              const r = await act(() => post<{ count: number }>('/graduates/transition', { ids: sel }))
              if (r) { setSel([]); sugg.reload(); list.reload(); toast(G.transitioned(r.count)) }
            }}>{G.transitionBtn(sel.length)}</button>
          </div>
          {!sugg.data.length ? <StaffEmpty title={G.noSuggested} /> : (
            <div className="sx-table-wrap">
              <table className="st-table">
                <thead><tr><th><input type="checkbox" aria-label={G.selectAll} onChange={(e) => setSel(e.target.checked ? sugg.data!.map((s) => s.id) : [])} /></th><th>{G.colName}</th><th>{G.colClass}</th><th>{G.colYear}</th><th>{G.colOpen}</th></tr></thead>
                <tbody>{sp.pageItems.map((s) => (
                  <tr key={s.id}>
                    <td><input type="checkbox" aria-label={G.select(s.full_name)} checked={sel.includes(s.id)} onChange={(e) => setSel(e.target.checked ? [...sel, s.id] : sel.filter((x) => x !== s.id))} /></td>
                    <td><b>{s.full_name}</b></td><td>{s.home_class}</td><td className="st-num">{s.graduation_year}</td><td className="st-num">{s.remaining}</td>
                  </tr>
                ))}</tbody>
              </table>
              <StaffPager {...sp.pager} />
            </div>
          )}
        </>
      ))}
      {tab === 'reminders' && (!rem.data ? <Loading error={rem.error} /> : !rem.data.length ? <div className="sx-empty-box" role="status">{G.noPrepared}</div> : <>{rp.pageItems.map((r) => (
        <div key={r.id} className="st-card sx-reminder">
          <div className="sx-card-row">
            <h3 className="sx-grow">{G.reminderFor(long(r.date))}</h3>
            {r.status === 'prepared' ? <button type="button" className="st-btn st-btn-primary" onClick={async () => { if (await act(() => post(`/graduates/reminders/${r.id}/send-now`), G.sentOk)) rem.reload() }}>{G.sendNow}</button> : <Chip tone="green">{G.sent}</Chip>}
          </div>
          <p className="sx-hint" style={{ marginTop: 4 }}>{G.channels((r.channels || []).map((c: string) => G.channelLabel[c] ?? c).join(', '))}</p>
          {r.recipients.map((x: any) => (
            <label key={x.id} className="sx-recipient" style={{ opacity: x.removed ? 0.5 : 1 }}>
              <input type="checkbox" checked={!x.removed} disabled={r.status !== 'prepared'} onChange={async () => { await act(() => post(`/graduates/reminders/recipients/${x.id}/toggle`)); rem.reload() }} />
              {x.student} <span className="sx-count">({G.openDebts(x.remaining)}{x.removed && x.removed_by ? ` · ${G.removedBy(x.removed_by)}` : ''})</span>
            </label>
          ))}
        </div>
      ))}<StaffPager {...rp.pager} /></>)}
      {editing && <EditGraduate g={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); list.reload() }} />}
      {debtsOf && <GraduateDebts g={debtsOf} onClose={() => { setDebtsOf(null); list.reload() }} />}
    </div>
  )
}
