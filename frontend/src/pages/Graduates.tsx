import { useState } from 'react'
import { patch, post } from '../api'
import { HDate } from '../components/HDate'
import { long } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, Tabs, useAct, useToast } from '../ui'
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
  if (!rows.length) return <Empty>{G.empty}</Empty>
  return (
    <div className="t-wrap">
      <table className="t">
        <thead><tr><th>{G.colName}</th><th>{G.colId}</th><th>{G.colClass}</th><th>{G.colContact}</th><th>{G.colState}</th><th>{G.colOpen}</th><th>{G.colSince}</th><th /></tr></thead>
        <tbody>{rows.map((g) => (
          <tr key={g.id}>
            <td>{g.full_name}{g.stop_reminders && <div className="faint">{G.noReminders}</div>}</td>
            <td className="num">{maskNationalId(g.national_id)}</td><td>{g.home_class}</td>
            <td><div className="num">{g.phone}</div><div className="faint">{g.email}</div></td>
            <td><span className={'tag ' + (g.grad_status === 'got_cert' ? 'ok' : g.grad_status === 'waiting_cert' ? 'mark' : '')}>{g.grad_status_label}</span></td>
            <td className="num">{g.remaining}</td><td>{g.grad_since && <HDate d={g.grad_since} long />}</td>
            <td style={{ whiteSpace: 'nowrap' }}>
              <button className="btn sm" onClick={() => onDebts(g)}>{G.debts}</button>
              <button className="btn sm ghost" onClick={() => onEdit(g)}>{G.edit}</button>
              {g.grad_status === 'waiting_cert' && g.remaining === 0 && <button className="btn sm primary" onClick={() => onCert(g)}>{G.gotCert}</button>}
            </td>
          </tr>
        ))}</tbody>
      </table>
    </div>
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
  return (
    <Modal title={G.debtsTitle(g.full_name)} onClose={onClose} wide>
      <div className="stack-sm">
        <div className="faint">{G.debtsHint}</div>
        {!data ? <Loading error={error} /> : !data.length ? <Empty>{G.noDebts}</Empty> : (
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{G.colExam}</th><th>{G.colDebtState}</th><th>{G.colRequest}</th><th /></tr></thead>
              <tbody>{data.map((d) => (
                <tr key={d.id}>
                  <td>{d.event}<div className="faint">{d.subject} · <HDate d={d.event_date} /></div></td>
                  <td>{d.status_label}</td>
                  <td>{d.active_request ? <>{d.active_request.status_label}{d.active_request.slot && <div className="faint"><HDate d={d.active_request.slot.date} /> {d.active_request.slot.time}</div>}</> : '—'}</td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {!d.active_request && ['open', 'in_progress'].includes(d.status) && <button className="btn sm" onClick={() => setOnBehalf(d)}>{G.openRequest}</button>}
                    {d.active_request?.status === 'awaiting_session_choice' && <button className="btn sm mark" onClick={() => setAssign(d)}>{G.assign}</button>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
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
  const [tab, setTab] = useState<'list' | 'transition' | 'reminders'>('list')
  const list = useApi<GraduateRow[]>('/graduates')
  const sugg = useApi<any[]>(tab === 'transition' ? '/graduates/suggested' : null)
  const rem = useApi<any[]>(tab === 'reminders' ? '/graduates/reminders' : null)
  const [sel, setSel] = useState<number[]>([])
  const [editing, setEditing] = useState<GraduateRow | null>(null)
  const [debtsOf, setDebtsOf] = useState<GraduateRow | null>(null)
  return (
    <div className="stack">
      <PageHead title={G.title} sub={G.sub} />
      <Tabs value={tab} onChange={setTab} tabs={[['list', G.tabList], ['transition', G.tabTransition], ['reminders', G.tabReminders]]} />
      {tab === 'list' && (!list.data ? <Loading error={list.error} /> : (
        <GraduatesTable rows={list.data} onEdit={setEditing} onDebts={setDebtsOf}
          onCert={async (g) => { if (await act(() => post(`/graduates/${g.id}/certificate`), G.certMarked)) list.reload() }} />
      ))}
      {tab === 'transition' && (!sugg.data ? <Loading error={sugg.error} /> : (
        <>
          <div className="row">
            <span className="muted">{G.transitionHint}</span>
            <span className="grow" />
            <button className="btn primary" disabled={!sel.length} onClick={async () => {
              const r = await act(() => post<{ count: number }>('/graduates/transition', { ids: sel }))
              if (r) { setSel([]); sugg.reload(); list.reload(); toast(G.transitioned(r.count)) }
            }}>{G.transitionBtn(sel.length)}</button>
          </div>
          {!sugg.data.length ? <Empty>{G.noSuggested}</Empty> : (
            <div className="t-wrap">
              <table className="t">
                <thead><tr><th><input type="checkbox" aria-label={G.selectAll} onChange={(e) => setSel(e.target.checked ? sugg.data!.map((s) => s.id) : [])} /></th><th>{G.colName}</th><th>{G.colClass}</th><th>{G.colYear}</th><th>{G.colOpen}</th></tr></thead>
                <tbody>{sugg.data.map((s) => (
                  <tr key={s.id}>
                    <td><input type="checkbox" aria-label={G.select(s.full_name)} checked={sel.includes(s.id)} onChange={(e) => setSel(e.target.checked ? [...sel, s.id] : sel.filter((x) => x !== s.id))} /></td>
                    <td>{s.full_name}</td><td>{s.home_class}</td><td className="num">{s.graduation_year}</td><td className="num">{s.remaining}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      ))}
      {tab === 'reminders' && (!rem.data ? <Loading error={rem.error} /> : !rem.data.length ? <Empty>{G.noPrepared}</Empty> : rem.data.map((r) => (
        <div key={r.id} className="card stack-sm">
          <div className="row spread">
            <h3>{G.reminderFor(long(r.date))}</h3>
            {r.status === 'prepared' ? <button className="btn primary" onClick={async () => { if (await act(() => post(`/graduates/reminders/${r.id}/send-now`), G.sentOk)) rem.reload() }}>{G.sendNow}</button> : <span className="tag ok">{G.sent}</span>}
          </div>
          <div className="faint">{G.channels((r.channels || []).map((c: string) => G.channelLabel[c] ?? c).join(', '))}</div>
          {r.recipients.map((x: any) => (
            <label key={x.id} className="check" style={{ display: 'flex', opacity: x.removed ? 0.5 : 1 }}>
              <input type="checkbox" checked={!x.removed} disabled={r.status !== 'prepared'} onChange={async () => { await act(() => post(`/graduates/reminders/recipients/${x.id}/toggle`)); rem.reload() }} />
              {x.student} <span className="faint">({G.openDebts(x.remaining)}{x.removed && x.removed_by ? ` · ${G.removedBy(x.removed_by)}` : ''})</span>
            </label>
          ))}
        </div>
      )))}
      {editing && <EditGraduate g={editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); list.reload() }} />}
      {debtsOf && <GraduateDebts g={debtsOf} onClose={() => { setDebtsOf(null); list.reload() }} />}
    </div>
  )
}
