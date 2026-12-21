import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Empty, Loading, Modal, PageHead, useAct } from '../ui'
import { T } from '../texts'

// סטטוס שיחה בספק השיחות (backend/app/services/voice.py)
const CALL_STATUS: Record<string, string> = T.demo.callStatus

export default function Demo() {
  const act = useAct()
  const { has } = useAuth()
  const { data, error, reload } = useApi<any>('/demo/outbox')
  const [mail, setMail] = useState<any>(null)
  return (
    <div className="stack">
      <PageHead title={T.demo.title} sub={T.demo.sub}>
        {/* ההרצה בשרת פתוחה רק למרכזת ולמזכירה (WORKERS). תפקיד-על לבדו רואה את התיבה בלבד (FIX31, #282) */}
        {(has('coordinator') || has('secretary')) && (
          <button className="btn primary" onClick={async () => { if (await act(() => post('/demo/run-daily'), T.demo.dailyDone)) reload() }}>{T.demo.runDaily}</button>
        )}
      </PageHead>
      {!data ? <Loading error={error} /> : (
        <div className="grid2" style={{ alignItems: 'start' }}>
          <div>
            <h2>{T.demo.emails(data.emails.length)}</h2>
            {!data.emails.length ? <Empty>{T.demo.noEmails}</Empty> : (
              <div className="t-wrap" style={{ maxHeight: 600 }}>
                <table className="t">
                  <thead><tr><th>{T.demo.colWhen}</th><th>{T.demo.colTo}</th><th>{T.demo.colSubject}</th></tr></thead>
                  <tbody>{data.emails.map((m: any) => <tr key={m.id} style={{ cursor: 'pointer' }} onClick={() => setMail(m)}><td className="num"><HDate at={m.at} /></td><td className="faint">{m.to}</td><td>{m.subject}</td></tr>)}</tbody>
                </table>
              </div>
            )}
          </div>
          <div>
            <h2>{T.demo.calls(data.calls.length)}</h2>
            {!data.calls.length ? <Empty>{T.demo.noCalls}</Empty> : (
              <div className="t-wrap" style={{ maxHeight: 600 }}>
                <table className="t">
                  <thead><tr><th>{T.demo.colWhen}</th><th>{T.demo.colTo}</th><th>{T.demo.colContent}</th><th>{T.demo.colStatus}</th></tr></thead>
                  <tbody>{data.calls.map((c: any) => (
                    <tr key={c.id}>
                      <td className="num"><HDate at={c.at} /></td>
                      <td>{c.student ? <>{c.student}<br /></> : null}<span className="num">{c.phone}</span></td>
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
          <div className="faint">{T.demo.to} {mail.to}</div>
          <iframe title="mail" srcDoc={mail.html} style={{ width: '100%', height: 460, border: '2px solid var(--ink)', background: '#fff', marginTop: 10 }} />
        </Modal>
      )}
    </div>
  )
}
