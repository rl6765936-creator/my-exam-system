import { useState } from 'react'
import { download } from '../api'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, useAct } from '../ui'
import { T } from '../texts'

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
      <PageHead title={T.reports.title} sub={data ? T.reports.sub(data.months) : ''}>
        <button className="btn" onClick={() => act(() => download(`/reports/old-debts?${q}&export=true`, T.reports.exportFile))}>{T.reports.export}</button>
      </PageHead>
      <div className="row wrap" style={{ marginBottom: 14 }}>
        <select aria-label={T.reports.colSubject} value={subject} onChange={(e) => setSubject(e.target.value)}><option value="">{T.reports.allSubjects}</option>{base.data?.subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select aria-label={T.reports.colClass} value={hc} onChange={(e) => setHc(e.target.value)}><option value="">{T.reports.allClasses}</option>{base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
      </div>
      {!data ? <Loading error={error} /> : !data.rows.length ? <Empty>{T.reports.empty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{T.reports.colStudent}</th><th>{T.reports.colClass}</th><th>{T.reports.colSubject}</th><th>{T.reports.colExam}</th><th>{T.reports.colExamDate}</th><th>{T.reports.colReason}</th><th>{T.reports.colCreated}</th><th>{T.reports.colState}</th></tr></thead>
            <tbody>{data.rows.map((r: any) => <tr key={r.id}><td>{r.student}</td><td>{r.home_class}</td><td>{r.subject}</td><td>{r.event}</td><td className="num"><HDate d={r.event_date} /></td><td>{r.reason}</td><td className="num"><HDate d={r.date} /></td><td>{r.status}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
