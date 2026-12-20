import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, download, patch } from '../api'
import { useAuth } from '../auth'
import { dateTime } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, Tabs, useAct } from '../ui'
import FileUpload, { MAX_UPLOAD_MB } from '../components/FileUpload'
import { T } from '../texts'
import { ImportPreview } from '../components/ImportPreview'
import { maskNationalId, maskRawCell } from '../nationalId'
import { ClashTable } from './ImportClashes'

const KINDS: [string, string, string][] = [
  ['board', 'לוח המבחנים', 'ייבוא חד-פעמי של לוח השנה הנוכחית מ-Google Sheets. כל שורה משויכת למרכזת לפי המקצוע או ההתמחות ונבדקת כמו בטופס האירוע. האירועים נשמרים כ"גמיש" (חוץ ממבחן חיצוני) ובלי התראות לתלמידות; התנגשויות לא חוסמות, והמרכזות מקבלות הודעה'],
  ['quiz', 'בחנים', 'רק התלמידות שלא עברו, בלי ציונים (ת"ז, פריט, תאריך, מקצוע). שורה עם ת"ז לא מוכרת עוברת לתור הטיפול'],
  ['viewing', 'צפייה בשיעורים', 'נוכחות בצפייה בשיעורים לדוגמה'],
  ['students', T.imports.kinds.students.label, T.imports.kinds.students.description],
]

export function Imports() {
  const { has, me } = useAuth()
  const act = useAct()
  const kinds = KINDS.filter(([k]) => !['board', 'students'].includes(k) || has('secretary'))
  const [kind, setKind] = useState(kinds[0][0])
  const [preview, setPreview] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const jobs = useApi<any[]>(has('secretary') ? '/imports' : null)
  const hasRecords = kind === 'quiz' || kind === 'viewing'
  return (
    <div className="stack">
      <PageHead title="ייבוא קבצים" sub="קובץ Excel ← תצוגה מקדימה ← שמירה. קובץ שכבר נקלט לא נשמר שוב" />
      <Tabs value={kind} tabs={kinds.map(([k, l]) => [k, l])} onChange={(k) => { setKind(k); setPreview(null); setReport(null) }} />
      <div className="card stack-sm">
        <div className="muted">{KINDS.find((k) => k[0] === kind)![2]}</div>
        <div className="row wrap">
          <button className="btn sm" onClick={() => act(() => download(`/imports/templates/${kind}.xlsx`, `תבנית-${kind}.xlsx`))}>הורדת תבנית</button>
          <FileUpload key={kind} path="/imports/preview" fields={{ kind, context: '{}' }} extensions={kind === 'board' ? ['.xlsx', '.csv'] : ['.xlsx']}
            label={T.imports.pick} hint={kind === 'board' ? T.importClashes.boardHint : T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
            onUploaded={(p) => { setReport(null); setPreview(p) }} />
        </div>
      </div>
      {preview && <ImportPreview p={preview} onDone={(r) => { setPreview(null); setReport(r ?? null); jobs.reload() }} />}
      {report && (
        <div className="card stack-sm">
          <h3>תוצאת הייבוא</h3>
          <div className="row wrap">
            <span className="tag ok">נשמרו: <b className="num">{report.saved}</b></span>
            <span className="tag mark">לתור: <b className="num">{report.queued}</b></span>
            <span className="tag">כפולות: <b className="num">{report.duplicates}</b></span>
            <span className="tag bad">שגיאות: <b className="num">{report.errors}</b></span>
          </div>
          {report.report && (report.report.length ? (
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
          <h2>ייבואים אחרונים</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>מתי</th><th>סוג</th><th>קובץ</th><th>מי</th><th>תוצאה</th></tr></thead>
              <tbody>{jobs.data.map((j) => (
                <tr key={j.id}><td className="num">{dateTime(j.at)}</td><td>{j.title}</td><td>{j.filename}</td><td>{j.user}</td>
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
                  <div className="faint">{Q.by(r.uploaded_by)} · {dateTime(r.at)}</div></td>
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
