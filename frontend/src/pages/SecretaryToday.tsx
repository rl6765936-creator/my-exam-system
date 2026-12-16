import { Link } from 'react-router-dom'
import { useApi } from '../hooks'
import { Empty, Loading, PageHead } from '../ui'

export default function SecretaryToday() {
  const { data, error } = useApi<any>('/home/secretary', { every: 120000 })
  if (!data) return <Loading error={error} />
  const active = data.groups.filter((g: any) => g.value)
  const quiet = data.groups.filter((g: any) => !g.value)
  return (
    <div className="stack">
      <PageHead title="מה מחכה לי היום" sub="כל מה שמחכה למזכירות, במקום אחד. אותה רשימה מגיעה גם במייל בבוקר" />
      {data.empty || !active.length ? <Empty>אין משימות להיום</Empty> : (
        <div className="grid3">
          {active.map((g: any) => (
            <Link key={g.key} to={g.link} className="counter" style={{ padding: 18 }}>
              <b style={{ fontSize: 46 }}>{g.value}</b>
              <span style={{ fontSize: 19 }}>{g.label}</span>
            </Link>
          ))}
        </div>
      )}
      {quiet.length > 0 && (
        <div className="row wrap">
          <span className="faint">אין כרגע:</span>
          {quiet.map((g: any) => <Link key={g.key} to={g.link} className="tag">{g.label}</Link>)}
        </div>
      )}
    </div>
  )
}
