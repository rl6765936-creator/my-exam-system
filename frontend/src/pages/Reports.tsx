import { useState } from 'react'
import { download } from '../api'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Chip, StaffEmpty, StaffHead, StaffPanel, StaffRow, StatTiles, usePaged } from '../components/StaffUI'
import { Loading, useAct } from '../ui'
import '../design-staff-reports.css'
import { T } from '../texts'

export function OldDebts() {
  const act = useAct()
  const base = useApi<any>('/basedata')
  const [subject, setSubject] = useState('')
  const [hc, setHc] = useState('')
  const q = new URLSearchParams()
  if (subject) q.set('subject_id', subject)
  if (hc) q.set('home_class_id', hc)
  const { data, error } = useApi<any>(`/reports/old-debts?${q}`)
  const rows: any[] = data?.rows ?? []
  const R = T.staffReports
  const { pageItems, pager } = usePaged(rows, 8, `${subject}|${hc}`)
  const oldest = rows.reduce<string | null>((m, r) => (m === null || r.date < m ? r.date : m), null)
  const students = new Set(rows.map((r) => r.student)).size
  const subjects = new Set(rows.map((r) => r.subject)).size
  return (
    <div>
      <StaffHead title={T.reports.title} sub={data ? T.reports.sub(data.months) : ''}>
        <button className="st-btn" onClick={() => act(() => download(`/reports/old-debts?${q}&export=true`, T.reports.exportFile))}>{T.reports.export}</button>
      </StaffHead>
      {data && (
        <StatTiles tiles={[
          { key: 'total', value: rows.length, label: R.tileTotal, pct: rows.length ? 100 : 0, color: 'var(--d-red)' },
          { key: 'students', value: students, label: R.tileStudents, pct: rows.length ? (students / rows.length) * 100 : 0 },
          { key: 'subjects', value: subjects, label: R.tileSubjects, pct: rows.length ? (subjects / rows.length) * 100 : 0, color: 'var(--d-yellow)' },
          { key: 'oldest', value: oldest ? <HDate d={oldest} /> : '-', label: R.tileOldest, pct: oldest ? 100 : 0, color: 'var(--d-muted-2)' },
        ]} />
      )}
      <div className="sr-filters" role="group" aria-label={R.filtersAria}>
        <select className="st-input" aria-label={T.reports.colSubject} value={subject} onChange={(e) => setSubject(e.target.value)}><option value="">{T.reports.allSubjects}</option>{base.data?.subjects.map((s: any) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <select className="st-input" aria-label={T.reports.colClass} value={hc} onChange={(e) => setHc(e.target.value)}><option value="">{T.reports.allClasses}</option>{base.data?.home_classes.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        {data && <span className="st-sub">{R.shown(rows.length)}</span>}
      </div>
      {!data ? <Loading error={error} /> : (
        <StaffPanel label={T.reports.title} tabs={[{ key: 'debts', label: T.reports.title, count: rows.length }]} activeTab="debts" onTab={() => {}} pager={pager}
          empty={<StaffEmpty title={R.emptyTitle}>{T.reports.empty}</StaffEmpty>}>
          {pageItems.length ? pageItems.map((r: any, i: number) => (
            <StaffRow key={r.id} name={r.student} avatar={r.student?.[0]} avatarIdx={i}
              sub={<>{r.home_class} · {r.subject} · {r.event} (<HDate d={r.event_date} />) · {r.reason} · <HDate d={r.date} /></>}
              chips={<Chip tone="yellow">{r.status}</Chip>} action={<span />} />
          )) : undefined}
        </StaffPanel>
      )}
    </div>
  )
}
