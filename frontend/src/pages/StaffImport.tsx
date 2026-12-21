import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, download, post } from '../api'
import FileUpload from '../components/FileUpload'
import { POLL_MS } from '../components/ImportPreview'
import { T } from '../texts'
import { StaffPager, usePaged } from '../components/StaffUI'
import { Icon, PageHead, useAct } from '../ui'

// ייבוא צוות מאקסל (U14, #455): רק תפקיד-על. השרת: routers/staff_import.py, services/staff_import.py

const BASE = '/admin/staff-import'

export type StaffRowData = {
  action: 'create' | 'update' | 'same'
  full_name: string
  username: string
  roles: string[]
  changes: string[]
  coordinators: string[]
}
type Row = { id: number; line: number; row: Record<string, string>; reason?: string; data?: StaffRowData }
export type StaffView = {
  import_id: number
  status: 'preview' | 'committed' | 'cancelled'
  processing?: boolean
  error?: string | null
  can_commit: boolean
  ok: Row[]
  errors: Row[]
  duplicates: Row[]
}
export type StaffReport = {
  created: number
  updated: number
  unchanged: number
  passwords: { full_name: string; username: string; password: string }[]
  skipped_assignments: string[]
}

const X = T.staffImport
const rolesText = (roles: string[]) => roles.map((r) => X.roles[r] ?? r).join(', ')

function Group({ title, rows, tone, open, errors }: { title: string; rows: Row[]; tone: string; open?: boolean; errors?: boolean }) {
  const paged = usePaged(rows)
  return (
    <details className="stack-sm" open={open && rows.length > 0} data-group={tone}>
      <summary><span className={`tag ${tone}`}>{title}: <b className="num">{rows.length}</b></span></summary>
      {!rows.length ? <div className="faint">{X.none}</div> : (
        <div className="t-wrap" style={{ maxHeight: 320 }}>
          <table className="t">
            <thead><tr><th>{X.colLine}</th><th>{X.colName}</th><th>{X.colUser}</th><th>{X.colRoles}</th><th>{errors ? X.colReason : X.colDetails}</th></tr></thead>
            <tbody>{paged.pageItems.map((x) => (
              <tr key={x.line}>
                <td className="num">{x.line}</td>
                <td>{x.data?.full_name ?? x.row['שם מלא']}</td>
                <td className="num">{x.data?.username ?? x.row['שם משתמש']}</td>
                <td>{x.data ? rolesText(x.data.roles) : x.row['תפקיד']}</td>
                <td>{errors ? x.reason : [
                  x.data?.changes.length ? X.changes(x.data.changes) : '',
                  x.data?.coordinators.length ? X.coordinatorsOf(x.data.coordinators) : '',
                ].filter(Boolean).join(' · ')}</td>
              </tr>
            ))}</tbody>
          </table>
          <StaffPager {...paged.pager} />
        </div>
      )}
    </details>
  )
}

/** תצוגה מקדימה: חדשות, עדכונים, בלי שינוי ושגיאות (כפולות בקובץ נספרות כשגיאה). */
export function StaffPreview({ p, onDone }: { p: StaffView; onDone: (report?: StaffReport) => void }) {
  const act = useAct()
  const [cur, setCur] = useState(p)
  useEffect(() => setCur(p), [p])
  useEffect(() => {
    if (!cur.processing) return
    const t = setInterval(async () => {
      try { setCur(await api<StaffView>(`${BASE}/${cur.import_id}`)) } catch { /* ננסה שוב */ }
    }, POLL_MS)
    return () => clearInterval(t)
  }, [cur.processing, cur.import_id])

  if (cur.processing) return <div className="card"><div className="note" role="status">{X.processing}</div></div>
  if (cur.error) return <div className="card stack"><div className="note bad" role="alert">{cur.error}</div></div>
  const by = (a: StaffRowData['action']) => cur.ok.filter((x) => x.data?.action === a)
  const created = by('create'), updated = by('update'), same = by('same')
  const errors = [...cur.errors, ...cur.duplicates.map((x) => ({ ...x, reason: X.duplicate }))].sort((a, b) => a.line - b.line)
  const toSave = created.length + updated.length
  return (
    <div className="card stack">
      <Group title={X.groupNew} rows={created} tone="ok" open />
      <Group title={X.groupUpdate} rows={updated} tone="mark" open />
      <Group title={X.groupSame} rows={same} tone="" />
      <Group title={X.groupErrors} rows={errors} tone="bad" open errors />
      {!toSave && <div className="note">{X.nothingToSave}</div>}
      <div className="row">
        {cur.can_commit && <button className="btn primary" disabled={!toSave} onClick={async () => {
          const r = await act(() => post<{ report: StaffReport }>(`${BASE}/${cur.import_id}/commit`), X.saved)
          if (r) onDone(r.report)
        }}>{X.save(toSave)}</button>}
        <button className="btn ghost" onClick={async () => {
          if (cur.status === 'preview') await post(`${BASE}/${cur.import_id}/cancel`).catch(() => {})
          onDone()
        }}>{X.cancel}</button>
      </div>
    </div>
  )
}

/** הסיכום אחרי השמירה, והסיסמאות הזמניות להדפסה – פתק לכל משתמשת. מוצג פעם אחת בלבד. */
export function StaffResult({ report }: { report: StaffReport }) {
  return (
    <div className="stack">
      <div className="card stack-sm no-print">
        <h3>{X.resultTitle}</h3>
        <div className="row wrap">
          <span className="tag ok">{X.resultCreated} <b className="num">{report.created}</b></span>
          <span className="tag mark">{X.resultUpdated} <b className="num">{report.updated}</b></span>
          <span className="tag">{X.resultSame} <b className="num">{report.unchanged}</b></span>
        </div>
        {report.skipped_assignments.length > 0 && (
          <div className="note bad">{X.skipped} {report.skipped_assignments.join(' · ')}</div>
        )}
      </div>
      {report.passwords.length > 0 && (
        <div className="card stack" data-testid="passwords">
          <div className="row no-print" style={{ justifyContent: 'space-between' }}>
            <h3>{X.passwordsTitle}</h3>
            <button className="btn" onClick={() => window.print()}><Icon name="print" /> {X.print}</button>
          </div>
          <div className="note no-print">{X.passwordsNote}</div>
          <div className="pw-notes" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 12 }}>
            {report.passwords.map((x) => (
              <div key={x.username} className="pw-note" style={{ border: '2px dashed var(--ink)', padding: 12, breakInside: 'avoid' }}>
                <div className="faint">{X.printHeader}</div>
                <b>{x.full_name}</b>
                <div>{X.noteUser}: <span className="num" dir="ltr">{x.username}</span></div>
                <div>{X.notePassword}: <b className="num" dir="ltr">{x.password}</b></div>
                <div className="faint">{X.noteChange}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default function StaffImport() {
  const act = useAct()
  const [params, setParams] = useSearchParams()
  const [preview, setPreview] = useState<StaffView | null>(null)
  const [report, setReport] = useState<StaffReport | null>(null)
  // קישור מההתראה של פענוח ברקע: ?import_id=
  const fromLink = params.get('import_id')
  useEffect(() => {
    if (!fromLink) return
    api<StaffView>(`${BASE}/${fromLink}`).then((v) => { if (v.status === 'preview') setPreview(v) }).catch(() => {})
  }, [fromLink])
  return (
    <div className="stack">
      <div className="no-print">
        <PageHead title={X.title} sub={X.sub}><Link className="btn ghost" to="/admin">{X.back}</Link></PageHead>
      </div>
      <div className="card stack-sm no-print">
        <div className="muted">{X.howTo}</div>
        <div className="row wrap">
          <button className="btn sm" onClick={() => act(() => download(`${BASE}/template.xlsx`, X.templateFile))}>{X.downloadTemplate}</button>
          <FileUpload<StaffView> path={`${BASE}/preview`} extensions={['.xlsx']} label={X.pick} done={X.previewReady}
            onUploaded={(p) => { setReport(null); setPreview(p) }} />
        </div>
      </div>
      {preview && <div className="no-print"><StaffPreview p={preview} onDone={(r) => {
        setPreview(null)
        setReport(r ?? null)
        if (fromLink) setParams({})
      }} /></div>}
      {report && <StaffResult report={report} />}
    </div>
  )
}
