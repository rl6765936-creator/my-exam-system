import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useApi } from '../hooks'
import { Chip, StaffEmpty, StaffHead, StatTiles } from '../components/StaffUI'
import { T } from '../texts'
import { Loading } from '../ui'
import { UnpaidMakeups } from '../components/MakeupPayments'
import '../design-staff-secretary.css'

export type TodayItem = {
  type: string; id: number; title: string; subtitle: string | null; link: string | null; tag: string | null; due_at: string | null
  // U5 (#412): של מרכזת ששויכה אליי, או עבודה כלל-מוסדית. false – של מרכזת אחרת (רואה, לא פועלת)
  mine?: boolean
  for_name?: string | null
}
export type TodaySection = { key: string; title: string; link: string; count: number; items: TodayItem[] }
export type TodayData = { sections: TodaySection[]; total: number; empty: boolean; mine_total?: number; only_mine?: boolean }

// החלטות 850–859: שלושה חלקים – רשימות שמחכות להזנה, ימי השלמה קרובים, בקשות שלא נענו בזמן.
// U5 (#412): בכל חלק הפריטים של המרכזות שלי ראשונים, ואפשר לסנן "רק שלי".
// STAFF-secretary: אריחי סיכום למעלה ומתחתם כרטיס רגוע לכל חלק
const TILE_COLOR: Record<string, string> = { lists: 'var(--d-blue)', makeup_days: 'var(--d-yellow)', overdue_requests: 'var(--d-red)' }

export function SecretaryTodayView({ data, onlyMine, onFilter, extra }: {
  data: TodayData; onlyMine?: boolean; onFilter?: (v: boolean) => void; extra?: ReactNode
}) {
  const t = T.secretaryToday
  const max = Math.max(1, ...data.sections.map((s) => s.count))
  return (
    <div className="sx-page">
      <StaffHead title={t.title} sub={t.sub}>
        {onFilter && (
          <div className="sx-seg" role="group" aria-label={t.filterLabel}>
            {([[false, t.allItems], [true, t.onlyMine]] as const).map(([v, label]) => (
              <button key={String(v)} type="button" className={'st-filter' + (!!onlyMine === v ? ' st-filter-on' : '')} aria-pressed={!!onlyMine === v} onClick={() => onFilter(v)}>{label}</button>
            ))}
          </div>
        )}
      </StaffHead>
      {data.empty
        ? <div className="st-card sx-empty-card"><StaffEmpty title={t.empty} /></div>
        : (
          <>
            <StatTiles tiles={data.sections.map((s) => ({
              key: s.key, value: s.count, label: s.title, pct: s.count ? Math.max(12, (s.count / max) * 100) : 0, color: TILE_COLOR[s.key],
            }))} />
            {data.mine_total !== undefined && <p className="st-sub sx-mine-count">{t.mineCount(data.mine_total)}</p>}
          </>
        )}
      {extra}
      {!data.empty && data.sections.map((s) => (
        <section key={s.key} data-section={s.key} className={`st-card sx-section${s.count ? '' : ' quiet'}`} aria-label={s.title}>
          <div className="sx-section-head">
            <h2 className="st-section-h">{s.title} <Chip tone={s.count ? 'blue' : 'gray'}>{s.count}</Chip></h2>
            <Link to={s.link} data-all className="st-link">{t.all}</Link>
          </div>
          {s.count === 0 ? <p className="sx-nothing">{t.nothing}</p> : (
            <ul className="sx-rows">
              {s.items.map((it) => (
                <li key={`${it.type}-${it.id}`} data-mine={it.mine === false ? 'no' : 'yes'} className={it.mine === false ? 'dimmed sx-dim' : undefined}>
                  <Link to={it.link || s.link} className="sx-row">
                    <span className="sx-row-main">
                      <b>{it.title}</b>
                      {(it.subtitle || it.for_name) && (
                        <span className="sx-row-sub">
                          {it.subtitle}{it.subtitle && it.for_name && ' · '}{it.for_name}
                        </span>
                      )}
                    </span>
                    <span className="sx-row-chips">
                      {it.mine === false && <Chip tone="gray">{t.notMine}</Chip>}
                      {it.tag && <Chip tone="yellow">{it.tag}</Chip>}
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
