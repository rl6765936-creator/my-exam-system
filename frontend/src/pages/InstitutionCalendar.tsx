import { useState } from 'react'
import { del, post } from '../api'
import { long } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Loading, PageHead, Seg, useAct } from '../ui'

export default function InstitutionCalendar() {
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/calendar')
  const [f, setF] = useState({ start: '', end: '', type: 'vacation', name: '' })
  const add = async () => {
    const r = await act(() => post('/calendar', { ...f, end: f.end || f.start }), 'נוסף ללוח. אירועים שנפלו על הימים האלה סומנו לטיפול')
    if (r) { setF({ start: '', end: '', type: 'vacation', name: '' }); reload() }
  }
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 380px', gap: 24, alignItems: 'start' }}>
      <div>
        <PageHead title="לוח שנה מוסדי" sub="חגים וחופשות. ימים אלה לא נספרים כימי לימודים בכל החישובים" />
        {!data ? <Loading error={error} /> : !data.length ? <Empty>אין ימים מיוחדים</Empty> : (
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>תאריך</th><th>שם</th><th>סוג</th><th /></tr></thead>
              <tbody>{data.map((d) => (
                <tr key={d.id}><td>{long(d.date)}</td><td>{d.name}</td><td>{d.type === 'holiday' ? 'חג' : 'חופשה'}</td>
                  <td><button className="btn sm ghost" onClick={async () => { if (await act(() => del(`/calendar/${d.id}`), 'הוסר')) reload() }}>הסרה</button></td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>
      <div className="card stack" style={{ position: 'sticky', top: 100 }}>
        <h2>הוספת ימים</h2>
        <Seg value={f.type} onChange={(v) => setF({ ...f, type: v })} options={[['vacation', 'חופשה'], ['holiday', 'חג']]} />
        <Field label="שם"><input type="text" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <div className="form-grid">
          <Field label="מתאריך"><input type="date" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} /></Field>
          <Field label="עד תאריך"><input type="date" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} /></Field>
        </div>
        <button className="btn primary" disabled={!f.start || !f.name.trim()} onClick={add}>הוספה ללוח</button>
      </div>
    </div>
  )
}
