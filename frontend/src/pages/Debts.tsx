import { useState } from 'react'
import { post } from '../api'
import { useAuth } from '../auth'
import { short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, ReasonBox, Seg, useAct } from '../ui'
import { maskNationalId } from '../nationalId'
import { DayDialog, onBehalfApi } from './student/StudentMakeups'

export default function Debts({ mine }: { mine?: boolean }) {
  const { has, me } = useAuth()
  const act = useAct()
  const [status, setStatus] = useState('open')
  const [subject, setSubject] = useState('')
  const [q, setQ] = useState('')
  const base = useApi<any>('/basedata')
  const { data, error, reload } = useApi<any[]>(`/debts?status=${status}${subject ? `&subject_id=${subject}` : ''}`)
  const [closing, setClosing] = useState<any>(null)
  const [noteFor, setNoteFor] = useState<any>(null)
  const [assign, setAssign] = useState<any>(null)
  const [onBehalf, setOnBehalf] = useState<any>(null)  // FIX7: בשם התלמידה – יום וסיבה, כמו אצל התלמידה
  const subjects = (base.data?.subjects || []).filter((s: any) => !mine || me?.subjects.some((m) => m.id === s.id))
  const rows = (data || []).filter((d) => !q || d.student.includes(q) || d.national_id.includes(q))

  return (
    <div>
      <PageHead title={mine ? 'חובות השלמה במקצועות שלי' : has('super_role') && !has('secretary') ? 'חובות פתוחים' : 'כל חובות ההשלמה'}
        sub="חוב נוצר כשרשימת נוכחות מאושרת: נעדרה, לא עברה או דחייה מאושרת" >
        <Seg value={status} onChange={setStatus} options={[['open', 'פתוחות'], ['all', 'כולל סגורות']]} />
      </PageHead>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <select value={subject} onChange={(e) => setSubject(e.target.value)}>
          <option value="">כל המקצועות</option>
          {subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <input type="search" placeholder="חיפוש תלמידה" value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="faint">{rows.length} חובות</span>
      </div>
      {!data ? <Loading error={error} /> : !rows.length ? <Empty>אין חובות להצגה</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>תלמידה</th><th>כיתה</th><th>מבחן</th><th>סיבה</th><th>מצב החוב</th><th>הבקשה הפעילה</th><th /></tr></thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id}>
                  <td>{d.student}{d.student_status === 'graduate' && <span className="tag mark" style={{ marginRight: 6 }}>בוגרת</span>}<div className="faint num">{maskNationalId(d.national_id)}</div></td>
                  <td>{d.home_class}</td>
                  <td>{d.event}<div className="faint">{d.subject} · {short(d.event_date)}</div></td>
                  <td>{d.reason_label}</td>
                  <td><span className={'tag ' + (d.status.startsWith('closed') ? 'ok' : d.status === 'cancelled' ? '' : 'mark')}>{d.status_label}</span>{d.close_reason && <div className="faint">{d.close_reason}</div>}</td>
                  <td>
                    {d.active_request ? <>{d.active_request.status_label}{d.active_request.slot && <div className="faint">מועד {short(d.active_request.slot.date)} {d.active_request.slot.time}</div>}<div className="faint">ניסיון {d.active_request.attempt}</div></> : <span className="faint">טרם הוגשה בקשה</span>}
                  </td>
                  <td style={{ whiteSpace: 'nowrap' }}>
                    {has('secretary') && !d.active_request && ['open', 'in_progress'].includes(d.status) && (
                      <button className="btn sm" onClick={() => setOnBehalf(d)}>פתיחת בקשה בשמה</button>
                    )}
                    {has('secretary') && d.student_status === 'graduate' && d.active_request?.status === 'awaiting_session_choice' && (
                      <button className="btn sm mark" onClick={() => setAssign(d)}>שיבוץ בוגרת</button>
                    )}
                    {has('coordinator') && me?.subjects.some((s) => s.name === d.subject) && ['open', 'in_progress'].includes(d.status) && (
                      <button className="btn sm ghost" onClick={() => setClosing(d)}>סגירה ידנית</button>
                    )}
                    {has('super_role') && <button className="btn sm ghost" onClick={() => setNoteFor(d)}>הערה</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {onBehalf && (
        <DayDialog card={{ id: onBehalf.id, subject: onBehalf.subject || onBehalf.event, next_action: 'request' }} mode="request"
          api={onBehalfApi(onBehalf.id)} onClose={() => { setOnBehalf(null); reload() }} />
      )}
      {closing && <CloseDuty d={closing} onClose={() => setClosing(null)} onDone={() => { setClosing(null); reload() }} />}
      {noteFor && (
        <Modal title={`הערת תפקיד-על על ${noteFor.student}`} onClose={() => setNoteFor(null)}>
          <div className="faint">ההערה מגיעה למרכזות המקצועות בסיכום היומי. התלמידה לא רואה אותה.</div>
          <ReasonBox label="הערה" sendText="שמירה" onCancel={() => setNoteFor(null)}
            onSend={async (t) => { if (await act(() => post(`/students/${noteFor.student_id}/notes`, { text: t }), 'ההערה נשלחה')) setNoteFor(null) }} />
        </Modal>
      )}
      {assign && <GradAssign d={assign} onClose={() => { setAssign(null); reload() }} />}
    </div>
  )
}

type CloseKind = 'exemption' | 'alternative_work' | 'other'

/** סגירה ידנית של חובה (025): סוג הנימוק, ופירוט שחובה רק ב"אחר". */
export function CloseDuty({ d, onClose, onDone }: { d: any; onClose: () => void; onDone: () => void }) {
  const act = useAct()
  const [kind, setKind] = useState<CloseKind>('exemption')
  const [reason, setReason] = useState('')
  const needsText = kind === 'other'
  return (
    <Modal title={`סגירה ידנית: ${d.student}`} onClose={onClose}>
      <div className="stack-sm">
        <div className="faint">הסגירה נרשמת בהיסטוריה.</div>
        <Seg<CloseKind> value={kind} onChange={setKind} options={[['exemption', 'פטור'], ['alternative_work', 'עבודה חלופית'], ['other', 'אחר']]} />
        <Field label={needsText ? 'פירוט (חובה)' : 'פירוט (לא חובה)'}>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} autoFocus />
        </Field>
        <div className="row">
          <button className="btn sm primary" disabled={needsText && !reason.trim()} onClick={async () => {
            if (await act(() => post(`/duties/${d.id}/close`, { kind, reason: reason.trim() || null }), 'החוב נסגר')) onDone()
          }}>סגירת החוב</button>
          <button className="btn sm ghost" onClick={onClose}>ביטול</button>
        </div>
      </div>
    </Modal>
  )
}

export function GradAssign({ d, onClose }: { d: any; onClose: () => void }) {
  const act = useAct()
  const { data } = useApi<any[]>(`/debts/${d.id}/slots`)
  const [slot, setSlot] = useState<number | null>(null)
  return (
    <Modal title={`שיבוץ בוגרת: ${d.student}`} onClose={onClose}>
      <div className="stack">
        <div className="faint">בוגרת לא נכנסת למערכת. המזכירות בוחרת מועד ומשבצת בפעולה אחת, והבוגרת מקבלת מייל וצינתוק.</div>
        <Field label="מועד השלמה">
          <select value={slot ?? ''} onChange={(e) => setSlot(Number(e.target.value))}>
            <option value="">בחרי מועד</option>
            {data?.map((s) => <option key={s.id} value={s.id}>{short(s.date)} {s.time}{s.needs_approval ? ' (דורש אישור מרכזת)' : ''}</option>)}
          </select>
        </Field>
        <button className="btn primary" disabled={!slot} onClick={async () => {
          if (await act(() => post(`/graduates/${d.student_id}/assign`, { request_id: d.active_request.id, slot_id: slot }), 'שובצה')) onClose()
        }}>שיבוץ</button>
      </div>
    </Modal>
  )
}
