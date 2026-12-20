import { Link } from 'react-router-dom'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead } from '../ui'

export type TodayItem = {
  type: string; id: number; title: string; subtitle: string | null; link: string | null; tag: string | null; due_at: string | null
}
export type TodaySection = { key: string; title: string; link: string; count: number; items: TodayItem[] }
export type TodayData = { sections: TodaySection[]; total: number; empty: boolean }

// החלטות 850–859: שלושה חלקים – רשימות שמחכות להזנה, ימי השלמה קרובים, בקשות שלא נענו בזמן
export function SecretaryTodayView({ data }: { data: TodayData }) {
  const t = T.secretaryToday
  return (
    <div className="stack">
      <PageHead title={t.title} sub={t.sub} />
      {data.empty && <Empty>{t.empty}</Empty>}
      {data.sections.map((s) => (
        <section key={s.key} data-section={s.key} className={`card stack${s.count ? '' : ' quiet'}`}
          style={s.count ? undefined : { opacity: 0.6 }}>
          <div className="row between">
            <h2 className="row">{s.title} <span className="tag ink">{s.count}</span></h2>
            <Link to={s.link} data-all>{t.all}</Link>
          </div>
          {s.count === 0 ? <span className="faint">{t.nothing}</span> : (
            <ul className="stack" style={{ listStyle: 'none', margin: 0, padding: 0 }}>
              {s.items.map((it) => (
                <li key={`${it.type}-${it.id}`}>
                  <Link to={it.link || s.link} className="row between">
                    <span><b>{it.title}</b>{it.subtitle && <> <span className="faint">{it.subtitle}</span></>}</span>
                    {it.tag && <span className="tag mark">{it.tag}</span>}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </div>
  )
}

export default function SecretaryToday() {
  const { data, error } = useApi<TodayData>('/home/secretary', { every: 120000 })
  if (!data) return <Loading error={error} />
  return <SecretaryTodayView data={data} />
}
