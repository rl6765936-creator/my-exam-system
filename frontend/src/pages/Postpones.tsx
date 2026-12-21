import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorText, post } from '../api'
import { BulkBar, BulkSummary, SelectAllBox, SelectBox, runBulk, useSelection, type BulkSummaryData } from '../components/BulkActions'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { PostponeDetailsView } from './student/PostponeFields'
import { Empty, Loading, PageHead, ReasonBox, useAct, useOnce, useToast } from '../ui'

const X = T.postponements
const B = T.bulk

export default function Postpones() {
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/postpone')
  const [rej, setRej] = useState<number | null>(null)
  const [busy, once] = useOnce()
  // מחזירה הצלחה, כדי שתיבת הנימוק תיסגר רק אחרי שהדחייה נשמרה (FIX67). נעולה בזמן שליחה
  const decide = async (id: number, approve: boolean, note?: string) => !!(await once(async () => {
    const ok = !!(await act(() => post(`/postpone/${id}/decide`, { approve, note }), approve ? X.approved : X.rejected))
    if (ok) reload()
    return ok
  }))
  // U9 (#448): אישור או דחייה של כל הנבחרות. רק בקשות ממתינות נבחרות; כל אחת עוברת את ההחלטה הבודדת בשרת
  const toast = useToast()
  const pending = (data || []).filter((r) => r.status === 'pending' && (r.can_decide !== false || r.secretary_can_approve))
  const pendingIds = pending.map((r) => r.id)
  const sel = useSelection(pendingIds)
  const canReject = pending.some((r) => sel.has(r.id) && r.can_decide !== false)
  const [bulkRej, setBulkRej] = useState(false)
  const [summary, setSummary] = useState<{ data: BulkSummaryData; approve: boolean } | null>(null)
  const decideSelected = (approve: boolean, note?: string) => once(async () => {
    try {
      const res = await runBulk('/postpone/bulk-decide', sel.ids, { approve, note })
      setBulkRej(false)
      setSummary({ data: res, approve })
      sel.clear()
      reload()
    } catch (e) {
      toast(errorText(e), true)
    }
  })
  return (
    <div>
      <PageHead title={X.staffTitle} sub={X.staffSub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{X.staffEmpty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th><SelectAllBox sel={sel} ids={pendingIds} /></th><th>{X.staffCols.student}</th><th>{X.staffCols.exam}</th><th>{X.staffCols.reason}</th><th>{X.staffCols.status}</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id}>
                <td>{pendingIds.includes(r.id) && <SelectBox sel={sel} id={r.id} name={r.student} />}</td>
                <td>{r.student}{r.urgent && r.status === 'pending' && <div><span className="tag bad">{X.urgent}</span></div>}{r.by_secretary && <div className="faint">{X.byStaff}</div>}</td>
                <td><Link to={`/events/${r.event_id}`}>{r.event}</Link><div className="faint num"><HDate d={r.event_date} /></div></td>
                <td>{r.reason}{r.reason_text && <div className="faint">{r.reason_text}</div>}<PostponeDetailsView details={r.details} note={r.note} /></td>
                <td><span className={'tag ' + (r.status === 'approved' ? 'ok' : r.status === 'pending' ? 'mark' : '')}>{r.status_label || r.status}</span>{r.decision_note && <div className="faint">{r.decision_note}</div>}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{r.status === 'pending' && r.can_decide === false && (
                  // מזכירה (R2, #241): רק אישור, ורק אם מרכזת המקצוע התירה
                  r.secretary_can_approve && <button className="btn sm primary" disabled={busy} onClick={() => decide(r.id, true)}>{T.onBehalf.approve}</button>
                )}{r.status === 'pending' && r.can_decide !== false && (rej === r.id ? (
                  <ReasonBox label={X.rejectReason} danger sendText={X.reject} onCancel={() => setRej(null)} onSend={async (t) => { if (await decide(r.id, false, t)) setRej(null) }} />
                ) : (
                  <><button className="btn sm primary" disabled={busy} onClick={() => decide(r.id, true)}>{X.approve}</button>{' '}<button className="btn sm" onClick={() => setRej(r.id)}>{X.reject}</button></>
                ))}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <BulkBar sel={sel} matching={pendingIds} busy={busy}>
        {bulkRej ? (
          <ReasonBox label={B.rejectReason} danger sendText={B.rejectSend} onCancel={() => setBulkRej(false)} onSend={(t) => decideSelected(false, t)} />
        ) : (
          <>
            <button className="btn sm primary" onClick={() => decideSelected(true)}>{B.approve}</button>
            {canReject && <button className="btn sm" onClick={() => setBulkRej(true)}>{B.reject}</button>}
          </>
        )}
      </BulkBar>
      {summary && (
        <BulkSummary summary={summary.data} line={summary.approve ? B.approved : B.rejected}
          names={Object.fromEntries((data || []).map((r) => [r.id, r.student]))} onClose={() => setSummary(null)} />
      )}
    </div>
  )
}
