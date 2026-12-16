import { post } from '../api'
import { useAuth } from '../auth'
import { long, short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead, useAct } from '../ui'

export default function Calls() {
  const { has } = useAuth()
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/calls')
  return (
    <div>
      <PageHead title="צינתוקים מתוכננים" sub="תזכורת טלפונית לתלמידות לפני מועד השלמה. מרכזת המקצוע יכולה לבטל צינתוק" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין צינתוקים מתוכננים</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>תלמידה</th><th>מבחן</th><th>מועד ההשלמה</th><th>יישלח</th><th /></tr></thead>
            <tbody>
              {data.map((c) => (
                <tr key={c.item_id} style={c.cancelled ? { opacity: 0.5 } : undefined}>
                  <td>{c.student}</td>
                  <td>{c.event}</td>
                  <td className="num">{c.slot_date && short(c.slot_date)}</td>
                  <td>{long(c.send_date)} · {c.morning ? 'בבוקר' : 'אחר הצהריים'}</td>
                  <td>{c.cancelled ? <span className="tag">בוטל</span> : has('coordinator') && (
                    <button className="btn sm" onClick={async () => { if (await act(() => post(`/calls/items/${c.item_id}/cancel`), 'הצינתוק בוטל')) reload() }}>ביטול</button>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
