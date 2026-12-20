import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { dateTime } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, Modal, PageHead, useAct } from '../ui'

// סטטוס שיחה בספק השיחות (backend/app/services/voice.py)
const CALL_STATUS: Record<string, string> = { scheduled: 'מתוזמנת', sent: 'יצאה', failed: 'נכשלה' }

export default function Demo() {
  const act = useAct()
  const { has } = useAuth()
  const { data, error, reload } = useApi<any>('/demo/outbox')
  const [mail, setMail] = useState<any>(null)
  return (
    <div className="stack">
      <PageHead title="כלי דמו" sub="באב הטיפוס מיילים וצינתוקים לא יוצאים החוצה. הם נשמרים כאן כדי שאפשר יהיה לראות מה נשלח">
        {/* ההרצה בשרת פתוחה רק למרכזת ולמזכירה (WORKERS). תפקיד-על לבדו רואה את התיבה בלבד (FIX31, #282) */}
        {(has('coordinator') || has('secretary')) && (
          <button className="btn primary" onClick={async () => { if (await act(() => post('/demo/run-daily'), 'המשימות היומיות רצו: תזכורות, תפוגות, צינתוקים וסיכום יומי')) reload() }}>הרצת המשימות היומיות עכשיו</button>
        )}
      </PageHead>
      {!data ? <Loading error={error} /> : (
        <div className="grid2" style={{ alignItems: 'start' }}>
          <div>
            <h2>מיילים ({data.emails.length})</h2>
            {!data.emails.length ? <Empty>אין מיילים</Empty> : (
              <div className="t-wrap" style={{ maxHeight: 600 }}>
                <table className="t">
                  <thead><tr><th>מתי</th><th>אל</th><th>נושא</th></tr></thead>
                  <tbody>{data.emails.map((m: any) => <tr key={m.id} style={{ cursor: 'pointer' }} onClick={() => setMail(m)}><td className="num">{dateTime(m.at)}</td><td className="faint">{m.to}</td><td>{m.subject}</td></tr>)}</tbody>
                </table>
              </div>
            )}
          </div>
          <div>
            <h2>צינתוקים ({data.calls.length})</h2>
            {!data.calls.length ? <Empty>אין צינתוקים</Empty> : (
              <div className="t-wrap" style={{ maxHeight: 600 }}>
                <table className="t">
                  <thead><tr><th>מתי</th><th>אל</th><th>תוכן</th><th>סטטוס</th></tr></thead>
                  <tbody>{data.calls.map((c: any) => (
                    <tr key={c.id}>
                      <td className="num">{dateTime(c.at)}</td>
                      <td>{c.student ? <>{c.student}<br /></> : null}<span className="num">{c.phone}</span></td>
                      <td>{c.text}</td>
                      <td>{CALL_STATUS[c.status] ?? c.status}{c.attempts > 1 ? ` (${c.attempts} ניסיונות)` : ""}</td>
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
          <div className="faint">אל: {mail.to}</div>
          <iframe title="mail" srcDoc={mail.html} style={{ width: '100%', height: 460, border: '2px solid var(--ink)', background: '#fff', marginTop: 10 }} />
        </Modal>
      )}
    </div>
  )
}
