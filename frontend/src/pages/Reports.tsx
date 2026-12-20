import { Fragment, useState } from 'react'
import { download, post } from '../api'
import { useAuth } from '../auth'
import { short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, Modal, PageHead, ReasonBox, useAct } from '../ui'

export function MissingReport() {
  const { has } = useAuth()
  const act = useAct()
  const base = useApi<any>('/basedata')
  const [hc, setHc] = useState('')
  const [spec, setSpec] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const [noteFor, setNoteFor] = useState<any>(null)
  const q = new URLSearchParams()
  if (hc) q.set('home_class_id', hc)
  if (spec) q.set('specialization_id', spec)
  if (start) q.set('start', start)
  if (end) q.set('end', end)
  const { data, error } = useApi<any[]>(`/reports/missing?${q}`)
  return (
    <div>
      <PageHead title="מה חסר" sub={has('secretary', 'super_role') ? 'כל המוסד: מבחנים, בחנים וצפייה שהתלמידות לא השלימו' : 'במקצועות שלך בלבד'}>
        <button className="btn" onClick={() => act(() => download(`/reports/missing?${q}&export=true`, 'דוח-חוסרים.xlsx'))}>ייצוא ל-Excel</button>
      </PageHead>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <select value={hc} onChange={(e) => setHc(e.target.value)}><option value="">כל הכיתות</option>{base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <select value={spec} onChange={(e) => setSpec(e.target.value)}><option value="">כל ההתמחויות</option>{base.data?.specializations.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <label className="check">מ־<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="check">עד <input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      </div>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין חוסרים</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>תלמידה</th><th>כיתה</th><th>מבחנים</th><th>בחנים</th><th>צפייה</th><th>הושלמו</th><th /></tr></thead>
            <tbody>
              {data.map((r) => (
                <Fragment key={r.student_id}>
                  <tr onClick={() => setOpen(open === r.student_id ? null : r.student_id)} style={{ cursor: 'pointer' }}>
                    <td><b>{r.name}</b></td><td>{r.home_class}</td>
                    <td className="num">{r.exam || ''}</td><td className="num">{r.quiz || ''}</td><td className="num">{r.viewing || ''}</td><td className="num faint">{r.completed || ''}</td>
                    <td>{has('super_role') && <button className="btn sm ghost" onClick={(e) => { e.stopPropagation(); setNoteFor(r) }}>הערה</button>}</td>
                  </tr>
                  {open === r.student_id && (
                    <tr><td colSpan={7} style={{ background: 'var(--sheet-2)' }}>
                      {r.items.map((i: any, k: number) => <div key={k}><span className="tag">{i.kind_label}</span> {i.item} · {i.subject} · <span className="num">{short(i.date)}</span>{i.completed && <span className="tag ok" style={{ marginRight: 6 }}>הושלם</span>}</div>)}
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {noteFor && (
        <Modal title={`הערת תפקיד-על על ${noteFor.name}`} onClose={() => setNoteFor(null)}>
          <ReasonBox label="הערה (מגיעה למרכזות בסיכום היומי)" sendText="שמירה" onCancel={() => setNoteFor(null)}
            onSend={async (t) => { if (await act(() => post(`/students/${noteFor.student_id}/notes`, { text: t }), 'נשלח')) setNoteFor(null) }} />
        </Modal>
      )}
    </div>
  )
}

export function OldDebts() {
  const act = useAct()
  const base = useApi<any>('/basedata')
  const [subject, setSubject] = useState('')
  const [hc, setHc] = useState('')
  const q = new URLSearchParams()
  if (subject) q.set('subject_id', subject)
  if (hc) q.set('home_class_id', hc)
  const { data, error } = useApi<any>(`/reports/old-debts?${q}`)
  return (
    <div>
      <PageHead title="חובות ותיקות" sub={data ? `חובות פתוחות שנוצרו לפני יותר מ-${data.months} חודשים` : ''}>
        <button className="btn" onClick={() => act(() => download(`/reports/old-debts?${q}&export=true`, 'חובות-ותיקות.xlsx'))}>ייצוא ל-Excel</button>
      </PageHead>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <select value={subject} onChange={(e) => setSubject(e.target.value)}><option value="">כל המקצועות</option>{base.data?.subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select value={hc} onChange={(e) => setHc(e.target.value)}><option value="">כל הכיתות</option>{base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
      </div>
      {!data ? <Loading error={error} /> : !data.rows.length ? <Empty>אין חובות ותיקות</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>תלמידה</th><th>כיתה</th><th>מקצוע</th><th>מבחן</th><th>תאריך המבחן</th><th>עילה</th><th>נוצר</th><th>מצב</th></tr></thead>
            <tbody>{data.rows.map((r: any) => <tr key={r.id}><td>{r.student}</td><td>{r.home_class}</td><td>{r.subject}</td><td>{r.event}</td><td className="num">{short(r.event_date)}</td><td>{r.reason}</td><td className="num">{short(r.date)}</td><td>{r.status}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
