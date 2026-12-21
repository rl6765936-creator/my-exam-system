import { useState } from 'react'
import '../design-staff-events.css'
import { api, download, patch, post } from '../api'
import { ImportPreview, type ImportView } from '../components/ImportPreview'
import { dateTime } from '../dates'
import { useApi } from '../hooks'
import { matchFailed, parseNationalIds } from '../failedList'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Empty, Loading, Modal, useAct } from '../ui'
import { StaffPager, usePaged } from '../components/StaffUI'

export type ResultRow = {
  id: number
  student_id: number
  name: string
  national_id: string
  status: string
  status_label: string
  source: string
  score: number | null
}

export type ResultsView = {
  event_id: number
  list_status: 'none' | 'pending' | 'approved'
  stage: 'attendance' | 'failed' | 'done'
  can_enter_failed: boolean
  allowed_statuses: string[]
  approved_by: string | null
  approved_at: string | null
  store_score: boolean
  counts: Record<string, number>
  rows: ResultRow[]
  can_enter?: boolean // U5 (#412): false – מזכירה שאינה משויכת למרכזת המבחן: צפייה בלבד
}

const tone = (s: string) => (s === 'absent' || s === 'failed' ? 'bad' : s === 'passed' ? 'ok' : s === 'postponed' ? 'mark' : '')

/**
 * לשונית "נוכחות ותוצאות" בדף המבחן, בשני שלבים (U1 #184; Issue #144): 1. נוכחות – ייבוא הקובץ או עדכון
 * ידני (נכחה / נעדרה); 2. רשימת מי שלא עברה לפי ת"ז, וכל שאר מי שנכחו "עברה". אין אישור של מרכזת.
 * ההרשאות נבדקות בשרת.
 */
export function EventAttendance({ eventId }: { eventId: number }) {
  const X = T.attendance
  const act = useAct()
  const { data, error, reload } = useApi<ResultsView>(`/events/${eventId}/results`)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportView | null>(null)
  const [onlyMissing, setOnlyMissing] = useState(false)
  const [failedText, setFailedText] = useState('')
  const [confirm, setConfirm] = useState(false)
  const paged = usePaged((onlyMissing ? data?.rows.filter((r) => r.status === 'not_entered') : data?.rows) ?? [], 15, String(onlyMissing))
  if (!data) return <Loading error={error} />

  const correct = async (r: ResultRow, status: string) => {
    if (await act(() => patch(`/results/${r.id}`, { status }), X.saved)) reload()
  }
  const doPreview = async () => {
    if (!file) return
    const fd = new FormData()
    fd.append('file', file)
    const p = await act(() => api<ImportView>(`/events/${eventId}/results/import`, { form: fd }))
    if (p) setPreview(p)
  }
  const ids = parseNationalIds(failedText)
  const match = matchFailed(ids, data.rows)
  const present = data.rows.filter((r) => r.status === 'present').length
  const saveFailed = async () => {
    if (await act(() => post(`/events/${eventId}/results/failed`, { national_ids: ids }), X.failedSaved)) {
      setConfirm(false)
      setFailedText('')
      reload()
    }
  }
  const rows = onlyMissing ? data.rows.filter((r) => r.status === 'not_entered') : data.rows
  const c = data.counts
  const canEnter = data.can_enter !== false

  return (
    <div className="stack">
      <div className="row wrap">
        {Object.keys(X.status).map((k) => (
          <span key={k} className={'tag ' + tone(k)}>{X.status[k]}: <b className="num">{c[k] ?? 0}</b></span>
        ))}
        <span className="grow" />
        <span className={'tag ' + (data.stage === 'done' ? 'ok' : data.stage === 'failed' ? 'mark' : '')} data-testid="stage">
          {X.stage[data.stage]}
        </span>
      </div>
      <div className="note plain">{X.stageHelp[data.stage]}</div>
      {data.stage === 'done' && data.approved_by && (
        <div className="note plain">{X.doneBy(data.approved_by, dateTime(data.approved_at ?? ''))}</div>
      )}

      {!canEnter && <div className="note" data-testid="not-assigned">{X.notAssigned}</div>}

      {data.stage === 'failed' && canEnter && (
        <div className="se-box stack-sm">
          <b>{X.failedTitle}</b>
          {!data.can_enter_failed ? (
            <div className="note">{X.failedNeedsAttendance(c.not_entered ?? 0)}</div>
          ) : (
            <>
              <span className="faint">{X.failedHint}</span>
              <textarea aria-label={X.failedLabel} value={failedText} onChange={(x) => setFailedText(x.target.value)}
                style={{ minHeight: 70 }} />
              {match.unknown.length > 0 && <div className="err" role="alert">{X.failedUnknown(match.unknown.join(', '))}</div>}
              {match.notPresent.length > 0 && (
                <div className="err" role="alert">{X.failedNotPresent(match.notPresent.map((r) => r.name).join(', '))}</div>
              )}
              <div className="row">
                <button className="st-btn st-btn-primary" disabled={match.unknown.length > 0 || match.notPresent.length > 0}
                  onClick={() => setConfirm(true)}>{X.failedCheck}</button>
              </div>
            </>
          )}
        </div>
      )}

      {data.stage !== 'done' && canEnter && <div className="se-box se-row">
        <b>{X.importTitle}</b>
        <button className="st-btn st-btn-sm" onClick={() => act(() => download(`/events/${eventId}/results/template.xlsx`, X.templateFile(eventId)))}>
          {X.template}
        </button>
        <input type="file" accept=".xlsx" aria-label={X.importTitle}
          onChange={(x) => { setFile(x.target.files?.[0] || null); setPreview(null) }} />
        <button className="st-btn st-btn-sm" disabled={!file} onClick={doPreview}>{X.preview}</button>
      </div>}
      {preview && <ImportPreview p={preview} onDone={() => { setPreview(null); setFile(null); reload() }} />}

      <label className="row">
        <input type="checkbox" checked={onlyMissing} onChange={(x) => setOnlyMissing(x.target.checked)} />
        {X.onlyNotEntered} (<span className="num">{c.not_entered ?? 0}</span>)
      </label>
      {!rows.length ? <Empty>{X.none}</Empty> : (
        <div>
          <table className="st-table">
            <thead><tr>
              <th>{X.cols.name}</th><th>{X.cols.nid}</th><th>{X.cols.status}</th>
              {data.store_score && <th>{X.cols.score}</th>}
              <th>{X.cols.source}</th><th>{X.cols.edit}</th>
            </tr></thead>
            <tbody>
              {paged.pageItems.map((r) => (
                <tr key={r.student_id}>
                  <td>{r.name}</td>
                  <td className="st-num">{maskNationalId(r.national_id)}</td>
                  <td><span className={'tag ' + tone(r.status)}>{r.status_label}</span></td>
                  {data.store_score && <td className="st-num">{r.score ?? ''}</td>}
                  <td className="faint">{X.source[r.source] ?? r.source}</td>
                  <td>
                    {r.status !== 'postponed' && canEnter && (
                      <select aria-label={`${X.cols.edit}: ${r.name}`} value={r.status} onChange={(x) => correct(r, x.target.value)}>
                        {!data.allowed_statuses.includes(r.status) && <option value={r.status} disabled>{X.status[r.status]}</option>}
                        {data.allowed_statuses.map((s) => <option key={s} value={s}>{X.status[s]}</option>)}
                      </select>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <StaffPager {...paged.pager} />
        </div>
      )}

      {confirm && (
        <Modal title={X.failedConfirmTitle} onClose={() => setConfirm(false)}>
          <div className="stack">
            <div className="row wrap">
              <span className="tag bad">{X.failedSummary(match.matched.length, present - match.matched.length)}</span>
            </div>
            {match.matched.length ? (
              <ul>{match.matched.map((r) => <li key={r.student_id}>{r.name} <span className="faint num">{maskNationalId(r.national_id)}</span></li>)}</ul>
            ) : <div className="note">{X.failedNone}</div>}
            <div className="note plain">{X.failedNote}</div>
            <div className="row">
              <button className="st-btn st-btn-primary" onClick={saveFailed}>{X.failedConfirm}</button>
              <button className="st-btn" onClick={() => setConfirm(false)}>{T.imports.cancel}</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
