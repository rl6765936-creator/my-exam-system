// "האירועים שלי" (משימה 017): כל האירועים שהמרכזת מנהלת. הסינון לפי תחום האחריות נעשה בשרת.
// עיצוב STAFF: אריחי מדדים, סינון בעיגולים וטבלה קומפקטית.
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import '../design-staff-events.css'
import { HDate } from '../components/HDate'
import { StaffEmpty, StaffHead, StaffPanel, StaffPipeline, StaffRow, usePaged } from '../components/StaffUI'
import { todayIso } from '../dates'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Loading } from '../ui'

const t = T.events
const FILTERS: [string, string][] = [
  ['', t.filters.all], ['pending_list', t.filters.pendingList], ['no_attendance', t.filters.noAttendance],
  ['missing_form', t.filters.missingForm],
]

type EventRow = {
  id: number; title: string; type: string; date: string; time: string; group: string
  students_count: number; status: string; status_label: string; list_status?: string
}

type TabKey = 'upcoming' | 'past' | 'drafts' | 'cancelled'
const DRAFT_STATUSES = ['draft', 'pending_approval', 'rejected', 'expired']

export default function MyEvents() {
  const [sp, setSp] = useSearchParams()
  const nav = useNavigate()
  const filter = sp.get('filter') || ''
  const [tab, setTab] = useState<TabKey>('upcoming')
  const { data, error } = useApi<EventRow[]>(`/events?scope=mine${filter ? `&filter=${filter}` : ''}`)
  const S = T.stEvents
  const today = todayIso()
  const all = data || []
  const published = all.filter((e) => e.status === 'published')
  const groups: Record<TabKey, EventRow[]> = {
    upcoming: published.filter((e) => e.date >= today),
    past: published.filter((e) => e.date < today),
    drafts: all.filter((e) => DRAFT_STATUSES.includes(e.status)),
    cancelled: all.filter((e) => e.status === 'cancelled'),
  }
  const listApproved = all.filter((e) => e.list_status === 'approved').length
  const { pageItems, pager } = usePaged(groups[tab], undefined, tab + filter)
  const activeStep = tab === 'drafts' ? 'draft' : tab === 'past' ? 'examined' : 'published'
  return (
    <div>
      <StaffHead title={t.myTitle} sub={t.mySub}>
        <button type="button" className="st-btn st-btn-yellow" onClick={() => nav('/events/new')}>{T.app.newEvent}</button>
      </StaffHead>
      <StaffPipeline label={S.pipelineLabel} active={activeStep} steps={[
        { key: 'draft', label: S.stepDraft, count: groups.drafts.length, hint: T.pipeHints.events.draft },
        { key: 'published', label: S.stepPublished, count: published.length, hint: T.pipeHints.events.published },
        { key: 'examined', label: S.stepExamined, count: groups.past.length, hint: T.pipeHints.events.examined },
        { key: 'results', label: S.stepResults, count: listApproved, hint: T.pipeHints.events.results },
      ]} onStep={(k) => setTab(k === 'draft' ? 'drafts' : k === 'published' ? 'upcoming' : 'past')} />
      <div className="se-bar" role="group" aria-label={S.filtersLabel}>
        {FILTERS.map(([v, l]) => (
          <button key={v} type="button" className={'st-filter' + (filter === v ? ' st-filter-on' : '')} aria-pressed={filter === v}
            onClick={() => setSp(v ? { filter: v } : {})}>{l}</button>
        ))}
      </div>
      {!data ? <Loading error={error} /> : (
        <StaffPanel label={S.tabsLabel} activeTab={tab} onTab={(k) => setTab(k as TabKey)} pager={pager}
          tabs={[
            { key: 'upcoming', label: S.tabUpcoming, count: groups.upcoming.length },
            { key: 'past', label: S.tabPast, count: groups.past.length },
            { key: 'drafts', label: S.tabDrafts, count: groups.drafts.length },
            { key: 'cancelled', label: S.tabCancelled, count: groups.cancelled.length },
          ]}
          empty={<StaffEmpty title={t.empty} />}>
          {pageItems.length ? pageItems.map((e, i) => (
            <StaffRow key={e.id} name={e.title} avatar={e.title.trim().charAt(0)} avatarIdx={i} onOpen={() => nav(`/events/${e.id}`)}
              sub={<><HDate d={e.date} /> · <span className="st-num">{e.time}</span> · {e.group}</>}
              chips={<>
                {e.status !== 'published' && <span className={e.status === 'draft' ? 'tag dashed' : e.status === 'pending_approval' ? 'tag mark' : 'tag bad'}>{e.status_label}</span>}
                {e.list_status === 'pending' && <span className="tag mark">{t.listPending}</span>}
                {e.list_status === 'approved' && <span className="tag ok">{t.listApproved}</span>}
              </>}
              action={<button type="button" className="st-btn st-btn-sm" aria-label={`${S.edit}: ${e.title}`} onClick={() => nav(`/events/${e.id}/edit`)}>{S.edit}</button>} />
          )) : undefined}
        </StaffPanel>
      )}
    </div>
  )
}
