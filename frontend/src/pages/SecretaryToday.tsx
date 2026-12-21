import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Empty, Loading, PageHead, Seg } from '../ui'
import { UnpaidMakeups } from '../components/MakeupPayments'

export type TodayItem = {
  type: string; id: number; title: string; subtitle: string | null; link: string | null; tag: string | null; due_at: string | null
  // U5 (#412): של מרכזת ששויכה אליי, או עבודה כלל-מוסדית. false – של מרכזת אחרת (רואה, לא פועלת)
  mine?: boolean
  for_name?: string | null
}
export type TodaySection = { key: string; title: string; link: string; count: number; items: TodayItem[] }
export type TodayData = { sections: TodaySection[]; total: number; empty: boolean; mine_total?: number; only_mine?: boolean }

// החלטות 850–859: שלושה חלקים – רשימות שמחכות להזנה, ימי השלמה קרובים, בקשות שלא נענו בזמן.
// U5 (#412): בכל חלק הפריטים של המרכזות שלי ראשונים, ואפשר לסנן "רק שלי"
export function SecretaryTodayView({ data, onlyMine, onFilter, extra }: {
  data: TodayData; onlyMine?: boolean; onFilter?: (v: boolean) => void; extra?: ReactNode
}) {
  const t = T.secretaryToday
  return (
    <div className="stack">
      <PageHead title={t.title} sub={t.sub}>
        {onFilter && (
          <div role="group" aria-label={t.filterLabel}>
            <Seg value={onlyMine ? 1 : 0} onChange={(v) => onFilter(v === 1)} options={[[0, t.allItems], [1, t.onlyMine]]} />
          </div>
        )}
      </PageHead>
      {data.mine_total !== undefined && !data.empty && <span className="faint">{t.mineCount(data.mine_total)}</span>}
      {extra}
      {data.empty && <Empty>{t.empty}</Empty>}
      {data.sections.map((s) => (
        <section key={s.key} data-section={s.key} className={`card stack${s.count ? '' : ' quiet dimmed'}`}>
          <div className="row between">
            <h2 className="row">{s.title} <span className="tag ink">{s.count}</span></h2>
            <Link to={s.link} data-all>{t.all}</Link>
          </div>
          {s.count === 0 ? <span className="faint">{t.nothing}</span> : (
            <ul className="stack" style={{ listStyle: 'none', margin: 0, padding: 0 }}>
              {s.items.map((it) => (
                <li key={`${it.type}-${it.id}`} data-mine={it.mine === false ? 'no' : 'yes'} className={it.mine === false ? 'dimmed' : undefined}>
                  <Link to={it.link || s.link} className="row between">
                    <span>
                      <b>{it.title}</b>{it.subtitle && <> <span className="faint">{it.subtitle}</span></>}
                      {it.for_name && <> <span className="faint">· {it.for_name}</span></>}
                    </span>
                    <span className="row">
                      {it.mine === false && <span className="tag">{t.notMine}</span>}
                      {it.tag && <span className="tag mark">{it.tag}</span>}
                    </span>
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
  const [onlyMine, setOnlyMine] = useState(false)
  const { data, error } = useApi<TodayData>(`/home/secretary${onlyMine ? '?only_mine=true' : ''}`, { every: 120000 })
  if (!data) return <Loading error={error} />
  return <SecretaryTodayView data={data} onlyMine={onlyMine} onFilter={setOnlyMine} extra={<UnpaidMakeups />} />
}
