// אישורים בשם מרכזת (R2, #241): מה שהמרכזות התירו למזכירה לאשר בשמן. רק אישור, בלי דחייה (ט61).
// בקשות אישור על התנגשות: /approvals. בקשות דחייה: /postpone. כאן: זכאות להשלמה ושינוי או ביטול של יום השלמה.
import { post } from '../api'
import { HDate } from '../components/HDate'
import { PostponeDetailsView } from './student/PostponeFields'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead, useAct } from '../ui'

const X = T.onBehalf

type Elig = { id: number; student: string; event: string; event_date: string; subject?: string | null; request_reason?: string | null; details?: Record<string, any> | null; note?: string | null; slot?: { date: string; time: string } | null }
type Change = { id: number; request_id: number; kind: 'change' | 'cancel'; reason: string; student: string; event: string; coordinator: string; slot: string | null; new_slot: string | null }
type Queue = { eligibility: Elig[]; changes: Change[] }

export default function OnBehalf() {
  const act = useAct()
  const { data, error, reload } = useApi<Queue>('/makeup-requests/on-behalf')
  if (!data) return <Loading error={error} />
  const approveEligibility = async (id: number) => {
    if (await act(() => post('/makeup-requests/eligibility', { ids: [id], approve: true }), X.approved)) reload()
  }
  const approveChange = async (id: number) => {
    if (await act(() => post(`/makeup-requests/changes/${id}/decide`, { approve: true }), X.approved)) reload()
  }
  const empty = !data.eligibility.length && !data.changes.length
  return (
    <div className="stack">
      <PageHead title={X.title} sub={X.sub} />
      {empty && <Empty>{X.empty}</Empty>}
      {data.eligibility.length > 0 && (
        <div className="card stack">
          <h2>{X.eligibility}</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{X.cols.student}</th><th>{X.cols.exam}</th><th>{X.cols.request}</th><th /></tr></thead>
              <tbody>{data.eligibility.map((r) => (
                <tr key={r.id}>
                  <td>{r.student}</td>
                  <td>{r.event}<div className="faint">{r.subject ? `${r.subject} · ` : ''}<HDate d={r.event_date} /></div></td>
                  <td>{r.slot ? <HDate d={r.slot.date} /> : ''}{r.request_reason && <div className="faint">{X.reason(r.request_reason)}</div>}<PostponeDetailsView details={r.details} note={r.note} /></td>
                  <td><button className="btn sm primary" onClick={() => approveEligibility(r.id)}>{X.approve}</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}
      {data.changes.length > 0 && (
        <div className="card stack">
          <h2>{X.changes}</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{X.cols.student}</th><th>{X.cols.exam}</th><th>{X.cols.request}</th><th>{X.cols.coordinator}</th><th /></tr></thead>
              <tbody>{data.changes.map((c) => (
                <tr key={c.id}>
                  <td>{c.student}</td>
                  <td>{c.event}</td>
                  <td>{c.kind === 'change' ? X.change : X.cancel}{c.new_slot && <div className="faint">{X.newDay(c.new_slot)}</div>}<div className="faint">{X.reason(c.reason)}</div></td>
                  <td>{c.coordinator}</td>
                  <td><button className="btn sm primary" onClick={() => approveChange(c.id)}>{X.approve}</button></td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
