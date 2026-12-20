// המזכירות פותחת בקשת השלמה בשם תלמידה (M3, #148 חלק 030). מאז FIX7 (#207): באותו מסלול של התלמידה –
// יום וסיבה לכל חובה (DayDialog), ו"נעדרה" בלבד עוברת לאישור המרכזת (החלטה 312). השרת רושם שהמזכירה פתחה.
// בוגרת (G1, #164 חלק 045): גם שיבוץ בפעולה אחת של בקשה שהזכאות שלה בתוקף ושמחכה ליום (GradAssign).
import { useState } from 'react'
import { short } from '../dates'
import { useApi } from '../hooks'
import { GradAssign } from '../pages/Debts'
import { DayDialog, onBehalfApi } from '../pages/student/StudentMakeups'
import { T } from '../texts'
import { Empty, Loading, Modal } from '../ui'

type DutyRow = {
  id: number; event: string; event_date: string; subject: string | null; reason_label: string; status: string
  student: string; student_id: number
  active_request: { id: number; status: string; status_label: string; opened_by: string | null } | null
}

const M = T.makeups

export function OpenRequestModal({ student, graduate, onClose }: {
  student: { id: number; name: string }; graduate?: boolean; onClose: () => void
}) {
  const { data, error, reload } = useApi<DutyRow[]>(`/students/${student.id}/debts`)
  const [duty, setDuty] = useState<DutyRow | null>(null)
  const [assign, setAssign] = useState<DutyRow | null>(null)
  const open = (data || []).filter((d) => ['open', 'in_progress'].includes(d.status))
  return (
    <>
    <Modal title={M.onBehalfTitle(student.name)} onClose={onClose} wide>
      <div className="stack">
        <div className="faint">{graduate ? T.graduates.onBehalfHint : M.onBehalfHint}</div>
        {!data ? <Loading error={error} /> : !open.length ? <Empty>{M.onBehalfNone}</Empty> : (
          <table className="t">
            <thead><tr><th>{M.cols.exam}</th><th>{M.cols.reason}</th><th /></tr></thead>
            <tbody>
              {open.map((d) => (
                <tr key={d.id}>
                  <td>{d.event}<div className="faint">{d.subject ? `${d.subject} · ` : ''}{short(d.event_date)}</div></td>
                  <td>{d.reason_label}</td>
                  <td>{!d.active_request ? (
                    <button className="btn sm" onClick={() => setDuty(d)}>{M.onBehalfOpen(d.event)}</button>
                  ) : graduate && d.active_request.status === 'awaiting_session_choice' ? (
                    <button className="btn sm mark" onClick={() => setAssign(d)}>{T.graduates.assign}</button>
                  ) : (
                    <span className="faint">{M.activeRequest}: {d.active_request.status_label}</span>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </Modal>
      {duty && (
        <DayDialog card={{ id: duty.id, subject: duty.subject || duty.event, next_action: 'request' }} mode="request"
          api={onBehalfApi(duty.id)} onClose={() => { setDuty(null); reload() }} />
      )}
      {assign && <GradAssign d={assign} onClose={() => { setAssign(null); reload() }} />}
    </>
  )
}
