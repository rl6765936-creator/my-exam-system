// המזכירות פותחת בקשת השלמה בשם תלמידה (M3, #148 חלק 030): אותה לוגיקה כמו אצל התלמידה,
// חובה אחת או כמה בשליחה אחת. השרת רושם שהמזכירה פתחה.
import { useState } from 'react'
import { post } from '../api'
import { short } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, Modal, useAct } from '../ui'

type DutyRow = {
  id: number; event: string; event_date: string; subject: string | null; reason_label: string; status: string
  active_request: { status_label: string; opened_by: string | null } | null
}

const M = T.makeups

export function OpenRequestModal({ student, onClose }: { student: { id: number; name: string }; onClose: () => void }) {
  const act = useAct()
  const { data, error, reload } = useApi<DutyRow[]>(`/students/${student.id}/debts`)
  const [sel, setSel] = useState<number[]>([])
  const open = (data || []).filter((d) => ['open', 'in_progress'].includes(d.status))
  const send = async () => {
    if (await act(() => post('/makeup-requests', { duty_ids: sel, student_id: student.id }), M.onBehalfDone)) {
      setSel([])
      reload()
    }
  }
  return (
    <Modal title={M.onBehalfTitle(student.name)} onClose={onClose} wide>
      <div className="stack">
        <div className="faint">{M.onBehalfHint}</div>
        {!data ? <Loading error={error} /> : !open.length ? <Empty>{M.onBehalfNone}</Empty> : (
          <table className="t">
            <thead><tr><th /><th>{M.cols.exam}</th><th>{M.cols.reason}</th><th /></tr></thead>
            <tbody>
              {open.map((d) => (
                <tr key={d.id}>
                  <td>{!d.active_request && (
                    <input type="checkbox" aria-label={M.select(d.event)} checked={sel.includes(d.id)}
                      onChange={(e) => setSel(e.target.checked ? [...sel, d.id] : sel.filter((x) => x !== d.id))} />
                  )}</td>
                  <td>{d.event}<div className="faint">{d.subject ? `${d.subject} · ` : ''}{short(d.event_date)}</div></td>
                  <td>{d.reason_label}</td>
                  <td>{d.active_request && <span className="faint">{M.activeRequest}: {d.active_request.status_label}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="row">
          <button className="btn primary" disabled={!sel.length} onClick={send}>{M.onBehalfSend(sel.length)}</button>
        </div>
      </div>
    </Modal>
  )
}
