import { useState } from 'react'
import { download } from '../api'
import { short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, useAct } from '../ui'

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
