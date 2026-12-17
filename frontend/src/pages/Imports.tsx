import { useState } from 'react'
import { download, post } from '../api'
import { useAuth } from '../auth'
import { dateTime, short } from '../dates'
import { useApi } from '../hooks'
import { Empty, Field, Loading, Modal, PageHead, Tabs, useAct } from '../ui'
import FileUpload, { MAX_UPLOAD_MB } from '../components/FileUpload'
import { T } from '../texts'
import { ImportPreview } from './EventPage'
import { maskNationalId } from '../nationalId'

const KINDS: [string, string, string][] = [
  ['board', 'לוח המבחנים', 'ייבוא הלוח שנבנה ב-Google Sheets. כל שורה נבדקת מול הלוח, והתנגשויות נשלחות למרכזות'],
  ['quiz', 'בחנים', 'נוכחות בבחנים. שורה עם ת"ז לא מוכרת עוברת לתור הטיפול'],
  ['viewing', 'צפייה בשיעורים', 'נוכחות בצפייה בשיעורים לדוגמה'],
  ['students', T.imports.kinds.students.label, T.imports.kinds.students.description],
]

export function Imports() {
  const { has } = useAuth()
  const act = useAct()
  const kinds = KINDS.filter(([k]) => !['board', 'students'].includes(k) || has('secretary'))
  const [kind, setKind] = useState(kinds[0][0])
  const [preview, setPreview] = useState<any>(null)
  const [report, setReport] = useState<any>(null)
  const jobs = useApi<any[]>(has('secretary') ? '/imports' : null)
  const hasRecords = kind === 'quiz' || kind === 'viewing'
  const records = useApi<any[]>(hasRecords ? `/quiz-records?kind=${kind}` : null)
  return (
    <div className="stack">
      <PageHead title="ייבוא קבצים" sub="קובץ Excel ← תצוגה מקדימה ← שמירה. אותו קובץ פעמיים מקבל אזהרה" />
      <Tabs value={kind} tabs={kinds.map(([k, l]) => [k, l])} onChange={(k) => { setKind(k); setPreview(null); setReport(null) }} />
      <div className="card stack-sm">
        <div className="muted">{KINDS.find((k) => k[0] === kind)![2]}</div>
        <div className="row wrap">
          <button className="btn sm" onClick={() => act(() => download(`/imports/templates/${kind}.xlsx`, `תבנית-${kind}.xlsx`))}>הורדת תבנית</button>
          <FileUpload key={kind} path="/imports/preview" fields={{ kind, context: '{}' }} extensions={['.xlsx']}
            label={T.imports.pick} hint={T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
            onUploaded={(p) => { setReport(null); setPreview(p) }} />
        </div>
      </div>
      {preview && <ImportPreview p={preview} onDone={(r) => { setPreview(null); setReport(r ?? null); jobs.reload(); records.reload() }} />}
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
              <b>דוח התנגשויות (נשלח למרכזות, ומופיע אצלן ב"דורש טיפול ממך"):</b>
              <table className="t">
                <thead><tr><th>אירוע</th><th>מול</th><th>תאריך</th><th>סוג</th><th>תלמידות</th></tr></thead>
                <tbody>{report.report.map((x: any, i: number) => <tr key={i}><td>{x.event}</td><td>{x.other}</td><td className="num">{short(x.date)}</td><td>{x.subkind}</td><td className="num">{x.students}</td></tr>)}</tbody>
              </table>
            </>
          ) : <div className="note ok">לא נמצאו התנגשויות בלוח שיובא</div>)}
        </div>
      )}
      {hasRecords && records.data && (
        <>
          <h2>רשומות שנשמרו</h2>
          {!records.data.length ? <Empty>אין רשומות</Empty> : (
            <div className="t-wrap" style={{ maxHeight: 360 }}>
              <table className="t">
                <thead><tr><th>תלמידה</th><th>פריט</th><th>מקצוע</th><th>תאריך</th><th>נכחה</th></tr></thead>
                <tbody>{records.data.map((r) => <tr key={r.id}><td>{r.student}</td><td>{r.item}</td><td>{r.subject}</td><td className="num">{short(r.date)}</td><td>{r.present ? 'כן' : <span className="tag bad">לא</span>}</td></tr>)}</tbody>
              </table>
            </div>
          )}
        </>
      )}
      {jobs.data && (
        <>
          <h2>ייבואים אחרונים</h2>
          <div className="t-wrap">
            <table className="t">
              <thead><tr><th>מתי</th><th>סוג</th><th>קובץ</th><th>מי</th><th>תוצאה</th></tr></thead>
              <tbody>{jobs.data.map((j) => (
                <tr key={j.id}><td className="num">{dateTime(j.at)}</td><td>{j.title}</td><td>{j.filename}</td><td>{j.user}</td>
                  <td className="faint">{j.counts ? `נשמרו ${j.counts.saved ?? 0} · לתור ${j.counts.queued ?? 0}` : j.status}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

export function ImportQueue() {
  const act = useAct()
  const { data, error, reload } = useApi<any[]>('/import-rows')
  const [row, setRow] = useState<any>(null)
  return (
    <div>
      <PageHead title="תור שורות ייבוא" sub="שורות שלא זוהו בייבוא. משייכים לתלמידה הנכונה או דוחים" />
      {!data ? <Loading error={error} /> : !data.length ? <Empty>אין שורות לטיפול</Empty> : (
        <div className="t-wrap">
          <table className="t">
            <thead><tr><th>ייבוא</th><th>תוכן השורה</th><th>למה לא זוהתה</th><th /></tr></thead>
            <tbody>{data.map((r) => (
              <tr key={r.id}>
                <td>{r.title}<div className="faint">{r.filename} · {dateTime(r.at)}</div></td>
                <td>{Object.entries(r.content).map(([k, v]) => <div key={k}><span className="faint">{k}:</span> {String(v)}</div>)}</td>
                <td>{r.reason}</td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  {r.kind !== 'board' && <button className="btn sm primary" onClick={() => setRow(r)}>שיוך לתלמידה</button>}{' '}
                  <button className="btn sm" onClick={async () => { if (await act(() => post(`/import-rows/${r.id}/resolve`, { reject: true }), 'השורה נדחתה')) reload() }}>דחייה</button>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {row && <PickStudent onClose={() => setRow(null)} onPick={async (sid) => { if (await act(() => post(`/import-rows/${row.id}/resolve`, { target_id: sid }), 'שויך')) { setRow(null); reload() } }} />}
    </div>
  )
}

export function PickStudent({ onClose, onPick }: { onClose: () => void; onPick: (id: number) => void }) {
  const [q, setQ] = useState('')
  const { data } = useApi<any[]>(`/students?q=${encodeURIComponent(q)}`)
  return (
    <Modal title="בחירת תלמידה" onClose={onClose}>
      <div className="stack">
        <Field label="חיפוש לפי שם או ת״ז"><input type="search" value={q} onChange={(e) => setQ(e.target.value)} autoFocus /></Field>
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
