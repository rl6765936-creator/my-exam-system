import { useState } from 'react'
import { api, download, patch, post } from '../api'
import { ImportPreview, type ImportView } from '../components/ImportPreview'
import { dateTime } from '../dates'
import { useApi } from '../hooks'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Empty, Loading, Modal, useAct } from '../ui'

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
  can_approve: boolean
  approver: string | null
  approved_by: string | null
  approved_at: string | null
  store_score: boolean
  counts: Record<string, number>
  rows: ResultRow[]
}

const EDITABLE = ['not_entered', 'present', 'absent', 'passed', 'failed']
const tone = (s: string) => (s === 'absent' || s === 'failed' ? 'bad' : s === 'passed' ? 'ok' : s === 'postponed' ? 'mark' : '')

/**
 * לשונית "נוכחות ותוצאות" בדף המבחן (Issue #144): ייבוא הקובץ של המורה (019), טבלת המשתתפות עם תיקון
 * ידני וסינון "טרם הוזן" (020), ואישור הרשימה בידי מרכזת המקצוע (021). ההרשאות נבדקות בשרת.
 */
export function EventAttendance({ eventId }: { eventId: number }) {
  const X = T.attendance
  const act = useAct()
  const { data, error, reload } = useApi<ResultsView>(`/events/${eventId}/results`)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportView | null>(null)
  const [onlyMissing, setOnlyMissing] = useState(false)
  const [confirm, setConfirm] = useState(false)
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
  const approve = async () => {
    if (await act(() => post(`/events/${eventId}/results/approve`), X.approved)) {
      setConfirm(false)
      reload()
    }
  }
  const rows = onlyMissing ? data.rows.filter((r) => r.status === 'not_entered') : data.rows
  const c = data.counts

  return (
    <div className="stack">
      <div className="row wrap">
        {Object.keys(X.status).map((k) => (
          <span key={k} className={'tag ' + tone(k)}>{X.status[k]}: <b className="num">{c[k] ?? 0}</b></span>
        ))}
        <span className="grow" />
        <span className={'tag ' + (data.list_status === 'approved' ? 'ok' : data.list_status === 'pending' ? 'mark' : '')}>
          {X.listLabel} {X.list[data.list_status]}
        </span>
        {data.can_approve && (
          <button className="btn primary" onClick={() => setConfirm(true)}>
            {X.approve} ({X.approveSummary(c.absent ?? 0, c.failed ?? 0)})
          </button>
        )}
      </div>
      {data.list_status === 'pending' && !data.can_approve && data.approver && (
        <div className="note plain">{X.waitingFor(data.approver)}</div>
      )}
      {data.list_status === 'approved' && data.approved_by && (
        <div className="note plain">{X.approvedBy(data.approved_by, dateTime(data.approved_at ?? ''))}</div>
      )}

      <div className="card flat row wrap">
        <b>{X.importTitle}</b>
        <button className="btn sm" onClick={() => act(() => download(`/events/${eventId}/results/template.xlsx`, `נוכחות-${eventId}.xlsx`))}>
          {X.template}
        </button>
        <input type="file" accept=".xlsx" aria-label={X.importTitle}
          onChange={(x) => { setFile(x.target.files?.[0] || null); setPreview(null) }} />
        <button className="btn sm" disabled={!file} onClick={doPreview}>{X.preview}</button>
      </div>
      {preview && <ImportPreview p={preview} onDone={() => { setPreview(null); setFile(null); reload() }} />}

      <label className="row">
        <input type="checkbox" checked={onlyMissing} onChange={(x) => setOnlyMissing(x.target.checked)} />
        {X.onlyNotEntered} (<span className="num">{c.not_entered ?? 0}</span>)
      </label>
      {!rows.length ? <Empty>{X.none}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr>
              <th>{X.cols.name}</th><th>{X.cols.nid}</th><th>{X.cols.status}</th>
              {data.store_score && <th>{X.cols.score}</th>}
              <th>{X.cols.source}</th><th>{X.cols.edit}</th>
            </tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.student_id}>
                  <td>{r.name}</td>
                  <td className="num">{maskNationalId(r.national_id)}</td>
                  <td><span className={'tag ' + tone(r.status)}>{r.status_label}</span></td>
                  {data.store_score && <td className="num">{r.score ?? ''}</td>}
                  <td className="faint">{X.source[r.source] ?? r.source}</td>
                  <td>
                    {r.status !== 'postponed' && (
                      <select aria-label={`${X.cols.edit}: ${r.name}`} value={r.status} onChange={(x) => correct(r, x.target.value)}>
                        {EDITABLE.map((s) => <option key={s} value={s}>{X.status[s]}</option>)}
                      </select>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {confirm && (
        <Modal title={X.approveTitle} onClose={() => setConfirm(false)}>
          <div className="stack">
            <div className="row wrap">
              <span className="tag bad">{X.status.absent}: <b className="num">{c.absent ?? 0}</b></span>
              <span className="tag bad">{X.status.failed}: <b className="num">{c.failed ?? 0}</b></span>
            </div>
            {(c.not_entered ?? 0) > 0 && <div className="note">{X.approveNotEntered(c.not_entered)}</div>}
            <div className="note plain">{X.approveNote}</div>
            <div className="row">
              <button className="btn primary" onClick={approve}>{X.approveConfirm}</button>
              <button className="btn ghost" onClick={() => setConfirm(false)}>{T.imports.cancel}</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
