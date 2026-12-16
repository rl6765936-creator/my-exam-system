import { useState } from 'react'
import { post } from '../api'
import { short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, useAct } from '../ui'

export default function Assignments() {
  const act = useAct()
  const { data, error, reload } = useApi<any>('/assignments')
  const [sel, setSel] = useState<number[]>([])
  if (!data) return <Loading error={error} />
  const clean = data.assignments.filter((a: any) => a.clean)
  const approve = async (ids: number[]) => {
    if (await act(() => post('/assignments/approve', { ids }), `${ids.length} שיבוצים אושרו`)) { setSel([]); reload() }
  }
  return (
    <div className="stack">
      <PageHead title="אישור שיבוצים" sub="תלמידה בחרה מועד. אחרי האישור היא מקבלת הודעה ונקבע לה צינתוק">
        {clean.length > 0 && <button className="btn primary" onClick={() => approve(clean.map((a: any) => a.id))}>אישור כל התקינים ({clean.length})</button>}
        {sel.length > 0 && <button className="btn mark" onClick={() => approve(sel)}>אישור המסומנים ({sel.length})</button>}
      </PageHead>
      {!data.assignments.length ? <Empty>אין שיבוצים שמחכים לאישור</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th /><th>תלמידה</th><th>מבחן</th><th>מועד</th><th>ניסיון</th><th>מצב</th></tr></thead>
            <tbody>
              {data.assignments.map((a: any) => (
                <tr key={a.id}>
                  <td>{a.clean && <input type="checkbox" checked={sel.includes(a.id)} onChange={(e) => setSel(e.target.checked ? [...sel, a.id] : sel.filter((x) => x !== a.id))} />}</td>
                  <td>{a.student}</td>
                  <td>{a.event}</td>
                  <td className="num">{a.slot && `${short(a.slot.date)} ${a.slot.time}`}</td>
                  <td className="num">{a.attempt}</td>
                  <td>{a.clean ? <span className="tag ok">תקין</span> : <span className="tag mark">מחכה לאישור חריגה של המרכזת</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <h2>בקשות שינוי וביטול שיבוץ</h2>
      {!data.changes.length ? <Empty>אין בקשות</Empty> : data.changes.map((c: any) => (
        <div key={c.id} className="card row spread">
          <div>
            <b>{c.kind === 'cancel' ? 'ביטול' : 'שינוי'} שיבוץ: {c.student}</b>
            <div className="faint">{c.event} · {c.slot && `${short(c.slot.date)} ${c.slot.time}`} · סיבה: {c.reason}</div>
          </div>
          <div className="row">
            <button className="btn sm primary" onClick={async () => { if (await act(() => post(`/slot-changes/${c.id}/decide`, { approve: true }), 'אושר')) reload() }}>אישור</button>
            <button className="btn sm" onClick={async () => { if (await act(() => post(`/slot-changes/${c.id}/decide`, { approve: false }), 'נדחה')) reload() }}>דחייה</button>
          </div>
        </div>
      ))}
    </div>
  )
}
