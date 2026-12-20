import { useState } from 'react'
import { post } from '../api'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, Tabs, useAct } from '../ui'
import { maskNationalId } from '../nationalId'

export default function Graduates() {
  const act = useAct()
  const [tab, setTab] = useState<'list' | 'transition' | 'reminders'>('list')
  const list = useApi<any[]>('/graduates')
  const sugg = useApi<any[]>(tab === 'transition' ? '/graduates/suggested' : null)
  const rem = useApi<any[]>(tab === 'reminders' ? '/graduates/reminders' : null)
  const [sel, setSel] = useState<number[]>([])
  return (
    <div className="stack">
      <PageHead title="בוגרות" sub="בוגרת לא נכנסת למערכת. ההשלמות שלה מנוהלות כאן, והתזכורות יוצאות פעמיים בשנה" />
      <Tabs value={tab} onChange={setTab} tabs={[['list', 'רשימת הבוגרות'], ['transition', 'מעבר לבוגרות'], ['reminders', 'תזכורות']]} />
      {tab === 'list' && (!list.data ? <Loading error={list.error} /> : !list.data.length ? <Empty>אין בוגרות</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>שם</th><th>ת"ז</th><th>כיתה</th><th>מצב</th><th>חובות פתוחים</th><th>בוגרת מאז</th><th /></tr></thead>
            <tbody>{list.data.map((g) => (
              <tr key={g.id}>
                <td>{g.full_name}</td><td className="num">{maskNationalId(g.national_id)}</td><td>{g.home_class}</td>
                <td><span className={'tag ' + (g.grad_status === 'got_cert' ? 'ok' : g.grad_status === 'waiting_cert' ? 'mark' : '')}>{g.grad_status_label}</span></td>
                <td className="num">{g.remaining}</td><td>{g.grad_since && <HDate d={g.grad_since} long />}</td>
                <td>{g.grad_status === 'waiting_cert' && <button className="btn sm primary" onClick={async () => { if (await act(() => post(`/graduates/${g.id}/certificate`), 'סומן: קיבלה תעודה')) list.reload() }}>קיבלה תעודה</button>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      ))}
      {tab === 'transition' && (!sugg.data ? <Loading error={sugg.error} /> : (
        <>
          <div className="row">
            <span className="muted">תלמידות שסיימו לפי שנת הסיום. התלמידות שיסומנו יהפכו לבוגרות והגישה שלהן תיחסם.</span>
            <span className="grow" />
            <button className="btn primary" disabled={!sel.length} onClick={async () => { if (await act(() => post('/graduates/transition', { ids: sel }), `${sel.length} הועברו לבוגרות`)) { setSel([]); sugg.reload(); list.reload() } }}>העברה לבוגרות ({sel.length})</button>
          </div>
          {!sugg.data.length ? <Empty>אין תלמידות להעברה</Empty> : (
            <div className="t-wrap">
              <table className="t">
                <thead><tr><th><input type="checkbox" onChange={(e) => setSel(e.target.checked ? sugg.data!.map((s) => s.id) : [])} /></th><th>שם</th><th>כיתה</th><th>שנת סיום</th><th>חובות פתוחים</th></tr></thead>
                <tbody>{sugg.data.map((s) => (
                  <tr key={s.id}>
                    <td><input type="checkbox" checked={sel.includes(s.id)} onChange={(e) => setSel(e.target.checked ? [...sel, s.id] : sel.filter((x) => x !== s.id))} /></td>
                    <td>{s.full_name}</td><td>{s.home_class}</td><td className="num">{s.graduation_year}</td><td className="num">{s.remaining}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      ))}
      {tab === 'reminders' && (!rem.data ? <Loading error={rem.error} /> : !rem.data.length ? <Empty>עדיין לא הוכנו תזכורות. הן מוכנות אוטומטית שבוע לפני המועד (או בהרצת המשימות היומיות בכלי הדמו)</Empty> : rem.data.map((r) => (
        <div key={r.id} className="card stack-sm">
          <div className="row spread">
            <h3>תזכורת ל-<HDate d={r.date} long /></h3>
            {r.status === 'prepared' ? <button className="btn primary" onClick={async () => { if (await act(() => post(`/graduates/reminders/${r.id}/send-now`), 'נשלח')) rem.reload() }}>שליחה עכשיו</button> : <span className="tag ok">נשלחה</span>}
          </div>
          {r.recipients.map((x: any) => (
            <label key={x.id} className="check" style={{ display: 'flex', opacity: x.removed ? 0.5 : 1 }}>
              <input type="checkbox" checked={!x.removed} disabled={r.status !== 'prepared'} onChange={async () => { await act(() => post(`/graduates/reminders/recipients/${x.id}/toggle`)); rem.reload() }} />
              {x.student} <span className="faint">({x.remaining} חובות)</span>
            </label>
          ))}
        </div>
      )))}
    </div>
  )
}
