import { useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { todayIso } from '../dates'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Chip, STAFF_PAGE_SIZE, StaffEmpty, StaffHead, StaffHomeCards, StaffPanel, StaffRow, usePaged } from '../components/StaffUI'
import { T } from '../texts'
import { Loading } from '../ui'
import '../design-staff-secretary.css'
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
// U5 (#412): בכל חלק הפריטים של המרכזות שלי ראשונים, ואפשר לסנן "רק שלי".
// STAFF-v6 (מסך 04): כרטיסי סיכום, ומלבן עם לשונית לכל חלק, 8 בעמוד.
export function SecretaryTodayView({ data, onlyMine, onFilter, extra }: {
  data: TodayData; onlyMine?: boolean; onFilter?: (v: boolean) => void; extra?: ReactNode
}) {
  const t = T.secretaryToday
  const nav = useNavigate()
  const me = useAuth()?.me
  const firstBusy = data.sections.find((s) => s.count)?.key ?? data.sections[0]?.key
  const [tab, setTab] = useState<string | null>(null)
  const sec = data.sections.find((s) => s.key === tab) ?? data.sections.find((s) => s.key === firstBusy)
  const paged = usePaged(sec?.items ?? [], STAFF_PAGE_SIZE, sec?.key)
  return (
    <div className="sx-page">
      <StaffHead title={t.title} sub={<><HDate d={todayIso()} long />{me?.full_name ? ` · ${me.full_name}` : ''}</>}>
        {onFilter && (
          <div className="sx-seg" role="group" aria-label={t.filterLabel}>
            {([[false, t.allItems], [true, t.onlyMine]] as const).map(([v, label]) => (
              <button key={String(v)} type="button" className={'st-filter' + (!!onlyMine === v ? ' st-filter-on' : '')} aria-pressed={!!onlyMine === v} onClick={() => onFilter(v)}>{label}</button>
            ))}
          </div>
        )}
      </StaffHead>
      {extra}
      {data.empty
        ? <div className="st-card sx-empty-card"><StaffEmpty title={t.empty} /></div>
        : (
          <>
            <StaffHomeCards cards={data.sections.map((s) => ({
              key: s.key, label: s.title, value: s.count, caption: s.count ? t.waitingCaption : t.nothing, cta: t.all, to: s.link, hot: s.key === firstBusy && s.count > 0,
            }))} />
            {data.mine_total !== undefined && <p className="st-sub sx-mine-count">{t.mineCount(data.mine_total)}</p>}
            {sec && (
              <StaffPanel label={t.tabsLabel} activeTab={sec.key} onTab={setTab} pager={paged.pager}
                tabs={data.sections.map((s) => ({ key: s.key, label: s.title, count: s.count }))}
                empty={<div className="st-panel-empty" data-section={sec.key}>{t.nothing}</div>}>
                {paged.pageItems.length > 0 ? (
                  <div data-section={sec.key}>
                    {paged.pageItems.map((it, i) => (
                      <div key={`${it.type}-${it.id}`} data-mine={it.mine === false ? 'no' : 'yes'} className={it.mine === false ? 'sx-dim' : undefined}>
                        <StaffRow name={it.title} avatar={(it.for_name || it.title).trim().charAt(0)} avatarIdx={i}
                          sub={[it.subtitle, it.for_name].filter(Boolean).join(' · ') || undefined}
                          chips={<>{it.mine === false && <Chip tone="gray">{t.notMine}</Chip>}{it.tag && <Chip tone="yellow">{it.tag}</Chip>}</>}
                          hot={i === 0} onOpen={() => nav(it.link || sec.link)} label={`${t.open}: ${it.title}`} />
                      </div>
                    ))}
                  </div>
                ) : null}
              </StaffPanel>
            )}
          </>
        )}
    </div>
  )
}

export default function SecretaryToday() {
  const [onlyMine, setOnlyMine] = useState(false)
  const { data, error } = useApi<TodayData>(`/home/secretary${onlyMine ? '?only_mine=true' : ''}`, { every: 120000 })
  if (!data) return <Loading error={error} />
  return <SecretaryTodayView data={data} onlyMine={onlyMine} onFilter={setOnlyMine} extra={<UnpaidMakeups />} />
}
