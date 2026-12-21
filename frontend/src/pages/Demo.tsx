import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { StaffEmpty, StaffHead } from '../components/StaffUI'
import { Loading, Modal, useAct } from '../ui'
import '../design-staff-reports.css'
import { T } from '../texts'

// סטטוס שיחה בספק השיחות (backend/app/services/voice.py)
const CALL_STATUS: Record<string, string> = T.demo.callStatus

export default function Demo() {
  const act = useAct()
  const { has } = useAuth()
  const { data, error, reload } = useApi<any>('/demo/outbox')
  const [mail, setMail] = useState<any>(null)
  return (
    <div>
      <StaffHead title={T.demo.title} sub={T.demo.sub}>
        {/* ההרצה בשרת פתוחה רק למרכזת ולמזכירה (WORKERS). תפקיד-על לבדו רואה את התיבה בלבד (FIX31, #282) */}
        {(has('coordinator') || has('secretary')) && (
          <button className="st-btn st-btn-primary" onClick={async () => { if (await act(() => post('/demo/run-daily'), T.demo.dailyDone)) reload() }}>{T.demo.runDaily}</button>
        )}
      </StaffHead>
      {!data ? <Loading error={error} /> : (
        <div className="sr-demo">
          <div>
            <h2 className="st-section-h">{T.demo.emails(data.emails.length)}</h2>
            {!data.emails.length ? <StaffEmpty title={T.staffReports.demoEmptyTitle}>{T.demo.noEmails}</StaffEmpty> : (
              <div className="sr-scroll">
                <table className="st-table">
                  <thead><tr><th>{T.demo.colWhen}</th><th>{T.demo.colTo}</th><th>{T.demo.colSubject}</th></tr></thead>
                  <tbody>{data.emails.map((m: any) => <tr key={m.id} className="st-click" onClick={() => setMail(m)}><td className="st-num"><HDate at={m.at} /></td><td>{m.to}</td><td>{m.subject}</td></tr>)}</tbody>
                </table>
              </div>
            )}
          </div>
          <div>
            <h2 className="st-section-h">{T.demo.calls(data.calls.length)}</h2>
            {!data.calls.length ? <StaffEmpty title={T.staffReports.demoEmptyTitle}>{T.demo.noCalls}</StaffEmpty> : (
              <div className="sr-scroll">
                <table className="st-table">
                  <thead><tr><th>{T.demo.colWhen}</th><th>{T.demo.colTo}</th><th>{T.demo.colContent}</th><th>{T.demo.colStatus}</th></tr></thead>
                  <tbody>{data.calls.map((c: any) => (
                    <tr key={c.id}>
                      <td className="st-num"><HDate at={c.at} /></td>
                      <td>{c.student ? <>{c.student}<br /></> : null}<span className="st-num">{c.phone}</span></td>
                      <td>{c.text}</td>
                      <td>{CALL_STATUS[c.status] ?? c.status}{c.attempts > 1 ? T.demo.attempts(c.attempts) : ""}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
      {mail && (
        <Modal title={mail.subject} onClose={() => setMail(null)} wide>
          <div className="st-sub">{T.demo.to} {mail.to}</div>
          <iframe title="mail" srcDoc={mail.html} style={{ width: '100%', height: 460, border: '1px solid var(--st-sheet-line)', borderRadius: 6, background: '#fff', marginTop: 10 }} />
        </Modal>
      )}
    </div>
  )
}
