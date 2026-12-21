import { useState } from 'react'
import { del, post, put } from '../api'
import { addDays } from '../dates'
import CalendarImport from '../components/CalendarImport'
import { DateInput, HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { T } from '../texts'
import { Chip, StaffEmpty, StaffHead, StaffPager, StatTiles, usePaged } from '../components/StaffUI'
import { Field, Loading, Seg, useAct } from '../ui'
import '../design-staff-reports.css'

type Day = { id: number; date: string; type: string; name: string }
export type Period = { start: string; end: string; name: string; type: string; days: number }

/** ימים רצופים בלוח עם אותו שם ואותו סוג = תקופה אחת (השרת שומר שורה לכל יום). */
export function toPeriods(days: Day[]): Period[] {
  const out: Period[] = []
  for (const d of [...days].sort((a, b) => a.date.localeCompare(b.date))) {
    const last = out[out.length - 1]
    if (last && last.name === d.name && last.type === d.type && addDays(last.end, 1) === d.date) {
      last.end = d.date
      last.days += 1
    } else {
      out.push({ start: d.date, end: d.date, name: d.name, type: d.type, days: 1 })
    }
  }
  return out
}

const range = (p: Period) => (p.start === p.end ? <HDate d={p.start} year /> : <><HDate d={p.start} year /> – <HDate d={p.end} year /></>)

const EMPTY = { start: '', end: '', type: 'vacation', name: '' }

export default function InstitutionCalendar() {
  const act = useAct()
  const { data, error, reload } = useApi<Day[]>('/calendar')
  const [f, setF] = useState(EMPTY)
  const [editing, setEditing] = useState<Period | null>(null)
  const C = T.calendar

  const reset = () => {
    setF(EMPTY)
    setEditing(null)
  }
  const submit = async () => {
    const body = { ...f, name: f.name.trim(), end: f.end || f.start }
    const r = editing
      ? await act(() => put('/calendar/period', { old_start: editing.start, old_end: editing.end, ...body }), C.saved)
      : await act(() => post('/calendar', body), C.added)
    if (r) {
      reset()
      reload()
    }
  }
  const remove = async (p: Period) => {
    if (!window.confirm(C.confirmRemove(p.name))) return
    if (await act(() => del(`/calendar/period?start=${p.start}&end=${p.end}`), C.removed)) {
      if (editing?.start === p.start) reset()
      reload()
    }
  }
  const startEdit = (p: Period) => {
    setEditing(p)
    setF({ start: p.start, end: p.end, type: p.type, name: p.name })
  }

  const periods = data ? toPeriods(data) : []
  const paged = usePaged(periods)
  const R = T.staffReports
  const daysOf = (type: string) => periods.filter((p) => p.type === type).reduce((n, p) => n + p.days, 0)
  return (
    <div>
      <StaffHead title={C.title} sub={C.sub} />
      {data && (
        <div className="sr-cal-tiles"><StatTiles tiles={[
          { key: 'periods', value: periods.length, label: R.calTilePeriods, pct: periods.length ? 100 : 0 },
          { key: 'holiday', value: daysOf('holiday'), label: R.calTileHolidays, pct: Math.min(100, daysOf('holiday') * 5), color: 'var(--d-yellow)' },
          { key: 'vacation', value: daysOf('vacation'), label: R.calTileVacation, pct: Math.min(100, daysOf('vacation') * 2), color: 'var(--d-red)' },
        ]} /></div>
      )}
      <div className="sr-cal">
        <div>
          {!data ? <Loading error={error} /> : !periods.length ? <StaffEmpty title={R.calEmptyTitle}>{C.empty}</StaffEmpty> : (
            <table className="st-table">
              <thead><tr><th>{C.colDates}</th><th>{C.colName}</th><th>{C.colType}</th><th>{C.colDays}</th><th /></tr></thead>
              <tbody>{paged.pageItems.map((p) => (
                <tr key={p.start} className={editing?.start === p.start && editing?.end === p.end ? 'st-hot' : undefined}>
                  <td className="st-num">{range(p)}</td>
                  <td><b>{p.name}</b></td>
                  <td><Chip tone={p.type === 'holiday' ? 'yellow' : 'blue'}>{p.type === 'holiday' ? C.holiday : C.vacation}</Chip></td>
                  <td className="st-num">{p.days}</td>
                  <td className="st-cell-actions">
                    <button className="st-link" onClick={() => startEdit(p)}>{C.edit}</button>
                    <button className="st-link st-link-muted" onClick={() => remove(p)}>{C.remove}</button>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          )}
          {periods.length > 0 && <StaffPager {...paged.pager} />}
          <CalendarImport onSaved={reload} />
        </div>
        <div className="st-card sr-cal-form">
          <h2 className="st-section-h">{editing ? C.editTitle : C.addTitle}</h2>
          <Seg value={f.type} onChange={(v) => setF({ ...f, type: v })} options={[['vacation', C.vacation], ['holiday', C.holiday]]} />
          <Field label={C.name}><input type="text" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <div className="form-grid">
            <Field label={C.start}><DateInput value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} /></Field>
            <Field label={C.end}><DateInput value={f.end} min={f.start || undefined} onChange={(e) => setF({ ...f, end: e.target.value })} /></Field>
          </div>
          <div className="st-actions">
            <button className="st-btn st-btn-primary" disabled={!f.start || !f.name.trim()} onClick={submit}>{editing ? C.save : C.add}</button>
            {editing && <button className="st-btn" onClick={reset}>{C.cancel}</button>}
          </div>
        </div>
      </div>
    </div>
  )
}
