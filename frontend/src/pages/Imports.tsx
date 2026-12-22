import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, download, patch } from '../api'
import { useAuth } from '../auth'
import { HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { Field, Loading, Modal, useAct } from '../ui'
import { Chip, StaffEmpty, StaffHead, StaffPanel, StaffPipeline, StaffRow, usePaged } from '../components/StaffUI'
import '../design-staff-students.css'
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

type ImportTab = 'new' | 'check' | 'clashes' | 'history'
/** סוגים שרק המזכירות מייבאות (כמו IMPORT_ROLES בשרת) */
const SECRETARY_ONLY = ['board', 'students', 'student_roster']
/** סוגים שמקבלים גם CSV (extensions של התבנית בשרת) */
const WITH_CSV = ['board', 'student_roster']

export function Imports() {
  const { has, me } = useAuth()
  const act = useAct()
  const kinds = KINDS.filter(([k]) => !SECRETARY_ONLY.includes(k) || has('secretary'))
  const [kind, setKind] = useState(kinds[0][0])
  const [tab, setTab] = useState<ImportTab>('new')
  const [preview, setPreview] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const jobs = useApi<any[]>(has('secretary') ? '/imports' : null)
  const hasRecords = kind === 'quiz' || kind === 'viewing'
  const X = T.staffStudents
  const jobList = jobs.data ?? []
  const waiting = jobList.filter((j) => j.status === 'preview' && (!preview || j.id !== preview.id))
  const committed = jobList.filter((j) => j.status === 'committed')
  const clashes: any[] = Array.isArray(report?.report) ? report.report : []
  const checkCount = (preview ? 1 : 0) + waiting.length
  const hist = usePaged(jobList, undefined, tab)
  const openJob = async (j: any) => {
    const v = await act(() => api(`/imports/${j.id}`))
    if (v) { setReport(null); setPreview(v); setTab('check') }
  }
  const step = tab === 'new' ? 'uploaded' : tab === 'check' ? 'checked' : tab === 'clashes' ? 'clashes' : 'saved'
  const tabs = [
    { key: 'new', label: X.tabNew },
    { key: 'check', label: X.tabCheck, count: checkCount },
    { key: 'clashes', label: X.tabClashes, count: clashes.length },
    ...(has('secretary') ? [{ key: 'history', label: X.tabHistory, count: jobList.length }] : []),
  ]
  return (
    <div>
      <StaffHead title={T.imports.pageTitle} sub={T.imports.pageSub} />
      <StaffPipeline label={X.pipelineLabel} active={step} steps={[
        { key: 'uploaded', label: X.stepUploaded, count: jobList.length, hint: T.pipeHints.imports.uploaded },
        { key: 'checked', label: X.stepChecked, count: checkCount, hint: T.pipeHints.imports.checked },
        { key: 'clashes', label: X.stepClashes, count: clashes.length, hint: T.pipeHints.imports.clashes },
        { key: 'saved', label: X.stepSaved, count: committed.length, hint: T.pipeHints.imports.saved },
      ]} onStep={(k) => setTab((k === 'uploaded' || k === 'saved' ? (has('secretary') ? 'history' : 'new') : k === 'checked' ? 'check' : 'clashes') as ImportTab)} />
      <StaffPanel label={X.importTabsLabel} activeTab={tab} onTab={(k) => setTab(k as ImportTab)} tabs={tabs}
        pager={tab === 'history' ? hist.pager : undefined}>
        {tab === 'new' && (
          <div className="sx-pane sx-stack">
            <div className="st-filters sx-filters" role="group" aria-label={X.importKindLabel}>
              {kinds.map(([k, l]) => (
                <button key={k} type="button" className={'st-filter' + (kind === k ? ' st-filter-on' : '')} aria-pressed={kind === k}
                  onClick={() => { setKind(k); setPreview(null); setReport(null) }}>{l}</button>
              ))}
            </div>
            <p className="sx-hint" style={{ margin: 0 }}>{KINDS.find((k) => k[0] === kind)![2]}</p>
            {kind === 'student_roster' && <p className="sx-hint" style={{ margin: 0 }}>{T.imports.roster.before}</p>}
            <div className="sx-card-row">
              <button type="button" className="st-btn st-btn-sm" onClick={() => act(() => download(`/imports/templates/${kind}.xlsx`, T.imports.templateFile(kind)))}>{T.imports.downloadTemplate}</button>
              <FileUpload key={kind} path="/imports/preview" fields={{ kind, context: '{}' }} extensions={WITH_CSV.includes(kind) ? ['.xlsx', '.csv'] : ['.xlsx']}
                label={T.imports.pick} hint={kind === 'board' ? T.importClashes.boardHint : kind === 'student_roster' ? T.imports.roster.hint(MAX_UPLOAD_MB) : T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
                onUploaded={(p) => { setReport(null); setPreview(p); setTab('check') }} />
            </div>
            {hasRecords && <p style={{ margin: 0 }}><Link to="/quiz-records">{T.quizzes.title}: {T.quizzes.subAll}</Link></p>}
          </div>
        )}
        {tab === 'check' && (
          <div className="sx-pane sx-stack">
            {preview && <ImportPreview p={preview} onDone={(r) => { setPreview(null); setReport(r ?? null); jobs.reload(); setTab(r?.report?.length ? 'clashes' : 'history') }} />}
            {waiting.map((j) => (
              <StaffRow key={j.id} name={j.filename} sub={<>{j.title} · {j.user} · <HDate at={j.at} /></>}
                action={j.user_id === me?.id ? <button type="button" className="st-btn st-btn-sm" onClick={() => openJob(j)}>{T.imports.open}</button> : undefined} />
            ))}
            {!preview && !waiting.length && <StaffEmpty title={X.checkEmpty} />}
          </div>
        )}
        {tab === 'clashes' && (
          <div className="sx-pane sx-stack">
            {report ? (
              <>
                <h2 className="st-section-h" style={{ margin: 0 }}>{T.imports.resultTitle}</h2>
                <ReportChips report={report} />
                {clashes.length ? (
                  <>
                    <b>{T.importClashes.reportTitle}</b>
                    <p className="sx-hint" style={{ margin: 0 }}>{T.importClashes.reportNote}</p>
                    <ClashTable items={clashes} />
                  </>
                ) : <div className="st-notice st-notice-green" style={{ margin: 0 }}>{T.importClashes.none}</div>}
                <Link to={`/import-clashes?import_id=${report.import_id}`}>{T.importClashes.openAll}</Link>
              </>
            ) : <><StaffEmpty title={X.clashesEmpty} /><Link to="/import-clashes">{T.importClashes.openAll}</Link></>}
          </div>
        )}
        {tab === 'history' && (hist.pageItems.length ? hist.pageItems.map((j, i) => (
          <StaffRow key={j.id} name={j.title} avatar={String(j.title || '').trim().charAt(0)} avatarIdx={i}
            sub={<>{j.filename} · {j.user} · <HDate at={j.at} /></>}
            chips={<span className="sx-result">{j.status === 'committed' && j.counts ? T.imports.counts(j.counts) : (j.error || T.imports.status[j.status] || j.status)}</span>}
            action={j.status === 'preview' && j.user_id === me?.id ? <button type="button" className="st-btn st-btn-sm" onClick={() => openJob(j)}>{T.imports.open}</button> : <span />} />
        )) : <StaffEmpty title={T.imports.recent} />)}
      </StaffPanel>
    </div>
  )
}

function ReportChips({ report }: { report: any }) {
  return (
    <div className="sx-card-row">
      <Chip tone="green">{T.imports.resultSaved} <b className="st-num">{report.saved}</b></Chip>
      <Chip tone="yellow">{T.imports.resultQueued} <b className="st-num">{report.queued}</b></Chip>
      <Chip tone="gray">{T.imports.resultDuplicates} <b className="st-num">{report.duplicates}</b></Chip>
      <Chip tone="red">{T.imports.resultErrors} <b className="st-num">{report.errors}</b></Chip>
      {report.report && !Array.isArray(report.report) && (
        <>
          <Chip tone="green">{T.imports.roster.resultAdded} <b className="st-num">{report.report.added}</b></Chip>
          <Chip tone="yellow">{T.imports.roster.resultUpdated} <b className="st-num">{report.report.updated}</b></Chip>
          <Chip tone="gray">{T.imports.roster.resultUnchanged} <b className="st-num">{report.report.unchanged}</b></Chip>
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
  const X = T.staffStudents
  return (
    <div>
      <StaffHead title={Q.title} sub={data?.length ? X.queueCount(data.length) : Q.sub} />
      {data?.length ? <p className="sx-hint">{Q.sub}</p> : null}
      {!data ? <Loading error={error} /> : !data.length ? <StaffEmpty title={Q.empty} /> : (
        <div className="sx-table-wrap">
          <table className="st-table">
            <thead><tr><th>{Q.import}</th><th>{Q.content}</th><th>{Q.why}</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id} data-row={r.id}>
                <td><b>{r.title}</b><span className="sx-sub">{r.filename} · {Q.line(r.row_no)}</span>
                  <span className="sx-sub">{Q.by(r.uploaded_by)} · <HDate at={r.at} /></span></td>
                <td className="sx-raw">{Object.entries(r.raw).map(([k, v]) => <div key={k}><span className="sx-count">{k}:</span> {maskRawCell(k, v)}</div>)}</td>
                <td><Chip tone="red">{r.error}</Chip></td>
                <td className="st-cell-actions">
                  <button type="button" className="st-btn st-btn-sm st-btn-primary" onClick={() => setRow(r)}>{r.kind === 'board' ? T.importClashes.assignCoordinator : Q.assign}</button>{' '}
                  <button type="button" className="st-btn st-btn-sm" onClick={async () => { if (await resolve(r, { reject: true }, Q.rejected)) reload() }}>{Q.reject}</button>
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
            <button key={s.id} type="button" className="btn ghost sx-pick" onClick={() => onPick(s.id)}>
              {s.full_name} <span className="faint sx-id">{maskNationalId(s.national_id)}</span> <span className="faint">{s.home_class}</span>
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
          <button key={c.id} type="button" className="btn ghost sx-pick" onClick={() => onPick(c.id)}>{c.name}</button>
        ))}
      </div>
    </Modal>
  )
}
