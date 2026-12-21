import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, download, patch } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, Tabs, useAct } from '../ui'
import FileUpload, { MAX_UPLOAD_MB } from '../components/FileUpload'
import { T } from '../texts'
import { ImportPreview } from '../components/ImportPreview'
import { maskNationalId, maskRawCell } from '../nationalId'
import { ClashTable } from './ImportClashes'

const KINDS: [string, string, string][] = [
  ['board', T.imports.kinds.board.label, T.imports.kinds.board.description],
  ['quiz', T.imports.kinds.quiz.label, T.imports.kinds.quiz.description],
  ['viewing', T.imports.kinds.viewing.label, T.imports.kinds.viewing.description],
  ['student_roster', T.imports.kinds.student_roster.label, T.imports.kinds.student_roster.description],
  ['students', T.imports.kinds.students.label, T.imports.kinds.students.description],
]

/** סוגים שרק המזכירות מייבאות (כמו IMPORT_ROLES בשרת) */
const SECRETARY_ONLY = ['board', 'students', 'student_roster']
/** סוגים שמקבלים גם CSV (extensions של התבנית בשרת) */
const WITH_CSV = ['board', 'student_roster']

export function Imports() {
  const { has, me } = useAuth()
  const act = useAct()
  const kinds = KINDS.filter(([k]) => !SECRETARY_ONLY.includes(k) || has('secretary'))
  const [kind, setKind] = useState(kinds[0][0])
  const [preview, setPreview] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const jobs = useApi<any[]>(has('secretary') ? '/imports' : null)
  const hasRecords = kind === 'quiz' || kind === 'viewing'
  return (
    <div className="stack">
      <PageHead title={T.imports.pageTitle} sub={T.imports.pageSub} />
      <Tabs value={kind} tabs={kinds.map(([k, l]) => [k, l])} onChange={(k) => { setKind(k); setPreview(null); setReport(null) }} />
      <div className="card stack-sm">
        <div className="muted">{KINDS.find((k) => k[0] === kind)![2]}</div>
        {kind === 'student_roster' && <div className="note">{T.imports.roster.before}</div>}
        <div className="row wrap">
          <button className="btn sm" onClick={() => act(() => download(`/imports/templates/${kind}.xlsx`, T.imports.templateFile(kind)))}>{T.imports.downloadTemplate}</button>
          <FileUpload key={kind} path="/imports/preview" fields={{ kind, context: '{}' }} extensions={WITH_CSV.includes(kind) ? ['.xlsx', '.csv'] : ['.xlsx']}
            label={T.imports.pick} hint={kind === 'board' ? T.importClashes.boardHint : kind === 'student_roster' ? T.imports.roster.hint(MAX_UPLOAD_MB) : T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
            onUploaded={(p) => { setReport(null); setPreview(p) }} />
        </div>
      </div>
      {preview && <ImportPreview p={preview} onDone={(r) => { setPreview(null); setReport(r ?? null); jobs.reload() }} />}
      {report && (
        <div className="card stack-sm">
          <h3>{T.imports.resultTitle}</h3>
          <div className="row wrap">
            <span className="tag ok">{T.imports.resultSaved} <b className="num">{report.saved}</b></span>
            <span className="tag mark">{T.imports.resultQueued} <b className="num">{report.queued}</b></span>
            <span className="tag">{T.imports.resultDuplicates} <b className="num">{report.duplicates}</b></span>
            <span className="tag bad">{T.imports.resultErrors} <b className="num">{report.errors}</b></span>
          </div>
          {report.report && !Array.isArray(report.report) && (
            <div className="row wrap">
              <span className="tag ok">{T.imports.roster.resultAdded} <b className="num">{report.report.added}</b></span>
              <span className="tag mark">{T.imports.roster.resultUpdated} <b className="num">{report.report.updated}</b></span>
              <span className="tag">{T.imports.roster.resultUnchanged} <b className="num">{report.report.unchanged}</b></span>
            </div>
          )}
          {Array.isArray(report.report) && (report.report.length ? (
            <>
              <b>{T.importClashes.reportTitle}</b>
              <div className="muted">{T.importClashes.reportNote}</div>
              <ClashTable items={report.report} />
              <Link to={`/import-clashes?import_id=${report.import_id}`}>{T.importClashes.openAll}</Link>
            </>
          ) : <div className="note ok">{T.importClashes.none}</div>)}
        </div>
      )}
      {hasRecords && <Link to="/quiz-records">{T.quizzes.title}: {T.quizzes.subAll}</Link>}
      {jobs.data && (
        <>
          <h2>{T.imports.recent}</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>{T.imports.colWhen}</th><th>{T.imports.colKind}</th><th>{T.imports.colFile}</th><th>{T.imports.colWho}</th><th>{T.imports.colResult}</th></tr></thead>
              <tbody>{jobs.data.map((j) => (
                <tr key={j.id}><td className="num"><HDate at={j.at} /></td><td>{j.title}</td><td>{j.filename}</td><td>{j.user}</td>
                  <td className="faint">{j.status === 'committed' && j.counts ? T.imports.counts(j.counts) : (j.error || T.imports.status[j.status] || j.status)}
                    {j.status === 'preview' && j.user_id === me?.id && <>{' '}
                      <button className="btn sm" onClick={async () => { const v = await act(() => api(`/imports/${j.id}`)); if (v) { setReport(null); setPreview(v) } }}>{T.imports.open}</button></>}
                  </td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

export type QueueRow = {
  id: number
  import_id: number
  row_no: number | null
  kind: string
  title: string
  raw: Record<string, string>
  error: string | null
  filename: string
  uploaded_by: string
  at: string
}

/** תור "שורות לטיפול" של המזכירות (011): שיוך שורה לתלמידה (והיא נשמרת) או דחייה. */
export function ImportQueue() {
  const act = useAct()
  const Q = T.imports.queue
  const { data, error, reload } = useApi<QueueRow[]>('/imports/queue')
  const [row, setRow] = useState<QueueRow | null>(null)
  const resolve = (r: QueueRow, body: { target_id?: number; reject?: boolean }, done: string) =>
    act(() => patch(`/import-rows/${r.id}`, body), done)
  return (
    <div>
      <PageHead title={Q.title} sub={Q.sub} />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>{Q.empty}</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>{Q.import}</th><th>{Q.content}</th><th>{Q.why}</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id} data-row={r.id}>
                <td>{r.title}<div className="faint">{r.filename} · {Q.line(r.row_no)}</div>
                  <div className="faint">{Q.by(r.uploaded_by)} · <HDate at={r.at} /></div></td>
                <td>{Object.entries(r.raw).map(([k, v]) => <div key={k}><span className="faint">{k}:</span> {maskRawCell(k, v)}</div>)}</td>
                <td>{r.error}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn sm primary" onClick={() => setRow(r)}>{r.kind === 'board' ? T.importClashes.assignCoordinator : Q.assign}</button>{' '}
                  <button className="btn sm" onClick={async () => { if (await resolve(r, { reject: true }, Q.rejected)) reload() }}>{Q.reject}</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {row && row.kind === 'board' && <PickCoordinator onClose={() => setRow(null)} onPick={async (cid) => { if (await resolve(row, { target_id: cid }, T.importClashes.assigned)) { setRow(null); reload() } }} />}
      {row && row.kind !== 'board' && <PickStudent onClose={() => setRow(null)} onPick={async (sid) => { if (await resolve(row, { target_id: sid }, Q.assigned)) { setRow(null); reload() } }} />}
    </div>
  )
}

export function PickStudent({ onClose, onPick }: { onClose: () => void; onPick: (id: number) => void }) {
  const [q, setQ] = useState('')
  const { data } = useApi<any[]>(`/students?q=${encodeURIComponent(q)}`)
  return (
    <Modal title={T.imports.queue.pick} onClose={onClose}>
      <div className="stack">
        <Field label={T.imports.queue.search}><input type="search" value={q} onChange={(e) => setQ(e.target.value)} autoFocus /></Field>
        <div style={{ maxHeight: 320, overflow: 'auto' }}>
          {data?.slice(0, 40).map((s) => (
            <button key={s.id} className="btn ghost" style={{ display: 'flex', width: '100%' }} onClick={() => onPick(s.id)}>
              {s.full_name} <span className="faint num">{maskNationalId(s.national_id)}</span> <span className="faint">{s.home_class}</span>
            </button>
          ))}
        </div>
      </div>
    </Modal>
  )
}

/** לוח המבחנים (E8): שורה שלא זוהתה משויכת למרכזת, והאירוע נוצר בשמה (אותה בדיקה כמו בטופס האירוע). */
export function PickCoordinator({ onClose, onPick }: { onClose: () => void; onPick: (id: number) => void }) {
  const { data } = useApi<{ coordinators: { id: number; name: string }[] }>('/basedata')
  return (
    <Modal title={T.importClashes.pickCoordinator} onClose={onClose}>
      <div style={{ maxHeight: 320, overflow: 'auto' }}>
        {!data ? <Loading /> : data.coordinators.map((c) => (
          <button key={c.id} className="btn ghost" style={{ display: 'flex', width: '100%' }} onClick={() => onPick(c.id)}>{c.name}</button>
        ))}
      </div>
    </Modal>
  )
}
