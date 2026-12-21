import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, download } from '../api'
import { useAuth } from '../auth'
import { DateInput, HDate } from '../components/HDate'
import { useApi } from '../hooks'
import { maskNationalId } from '../nationalId'
import { T } from '../texts'
import { Field, Loading, useAct } from '../ui'
import '../design-staff-events.css'
import { StaffEmpty, StaffHead, StaffPager, usePaged } from '../components/StaffUI'
import FileUpload, { MAX_UPLOAD_MB } from '../components/FileUpload'
import { ImportPreview, type ImportView } from '../components/ImportPreview'

type Kind = 'quiz' | 'viewing'

export type QuizRecordRow = {
  id: number
  kind: Kind
  kind_label: string
  item: string
  date: string
  subject_id: number | null
  subject: string | null
  student_id: number
  student: string
  national_id: string
  present: boolean
  result: 'pass' | 'fail' | null
  import_id: number | null
  filename: string | null
}

type ImportResult = { saved: number; queued: number; duplicates: number; errors: number }

/**
 * בחנים ונוכחות בצפייה (משימה 052, אפיון עסקי §6.1.6): הרשומות שנקלטו מאקסל, עם סינון.
 * מרכזות ומזכירות גם מייבאות מכאן (רכיב הייבוא המשותף). מרכזת רואה ומייבאת רק את המקצועות שלה – בשרת.
 */
export function QuizRecords() {
  const { has } = useAuth()
  const act = useAct()
  const Q = T.quizzes
  const [kind, setKind] = useState<Kind>('quiz')
  const [subject, setSubject] = useState('')
  const [presence, setPresence] = useState('')
  const [text, setText] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [preview, setPreview] = useState<ImportView | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)
  // קישור מהתראת "התצוגה המקדימה מוכנה" (פענוח ברקע): פותחים את הייבוא בטאב של הסוג שלו (FIX60, החלטה 1300)
  const [sp, setSp] = useSearchParams()
  const importId = sp.get('import_id')
  useEffect(() => {
    if (!importId) return
    setSp((p) => { p.delete('import_id'); return p }, { replace: true })
    act(() => api<ImportView>(`/imports/${importId}`)).then((v) => {
      if (!v) return
      if (v.kind === 'quiz' || v.kind === 'viewing') setKind(v.kind)
      setResult(null)
      setPreview(v)
    })
  }, [importId]) // eslint-disable-line react-hooks/exhaustive-deps
  const base = useApi<{ subjects: { id: number; name: string }[] }>('/basedata')
  const q = new URLSearchParams({ kind })
  if (subject) q.set('subject_id', subject)
  if (presence) q.set('present', presence)
  if (text.trim()) q.set('q', text.trim())
  if (start) q.set('start', start)
  if (end) q.set('end', end)
  const records = useApi<{ total: number; items: QuizRecordRow[] }>(`/quiz-records?${q}`)
  const canImport = has('coordinator', 'secretary')
  const paged = usePaged(records.data?.items ?? [], undefined, `${kind}|${subject}|${presence}|${text}|${start}|${end}`)

  return (
    <div>
      <StaffHead title={Q.title} sub={has('secretary', 'super_role') ? Q.subAll : Q.subMine} />
      <div className="se-bar" role="group" aria-label={Q.title}>
        {(['quiz', 'viewing'] as Kind[]).map((k) => (
          <button key={k} type="button" className={'st-filter' + (k === kind ? ' st-filter-on' : '')} aria-pressed={k === kind}
            onClick={() => { setKind(k); setPresence(''); setPreview(null); setResult(null) }}>{Q.kinds[k]}</button>
        ))}
      </div>

      {canImport && (
        <div className="se-box se-stack" style={{ marginBottom: 20 }}>
          <div>
            <h3>{Q.importTitle(Q.kinds[kind])}</h3>
            <div className="st-sub" style={{ marginTop: 0 }}>{Q.importHint[kind]}</div>
          </div>
          <div className="se-row">
            <button className="st-btn st-btn-sm" onClick={() => act(() => download(`/imports/templates/${kind}.xlsx`, T.imports.templateFile(kind)))}>{Q.template}</button>
            <FileUpload key={kind} path="/imports/preview" fields={{ kind, context: '{}' }} extensions={['.xlsx']}
              label={T.imports.pick} hint={T.imports.hint(MAX_UPLOAD_MB)} done={T.imports.previewReady}
              onUploaded={(p) => { setResult(null); setPreview(p as ImportView) }} />
          </div>
        </div>
      )}
      {preview && <ImportPreview p={preview} onDone={(r) => { setPreview(null); setResult(r ?? null); records.reload() }} />}
      {result && (
        <div className="se-box se-result" style={{ marginBottom: 20 }} role="status">
          <span className="tag ok">{Q.result.saved}: <b className="num">{result.saved}</b></span>
          <span className="tag mark">{Q.result.queued}: <b className="num">{result.queued}</b></span>
          <span className="tag">{Q.result.duplicates}: <b className="num">{result.duplicates}</b></span>
          <span className="tag bad">{Q.result.errors}: <b className="num">{result.errors}</b></span>
        </div>
      )}

      <div className="se-filters" role="group" aria-label={T.stEvents.quizFilters}>
        <Field label={Q.filters.search}><input type="search" value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <Field label={Q.filters.subject}>
          <select value={subject} onChange={(e) => setSubject(e.target.value)}>
            <option value="">{Q.filters.allSubjects}</option>
            {base.data?.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Field>
        {kind === 'viewing' && <Field label={Q.filters.presence}>
          <select value={presence} onChange={(e) => setPresence(e.target.value)}>
            <option value="">{Q.filters.all}</option>
            <option value="true">{Q.present}</option>
            <option value="false">{Q.absent}</option>
          </select>
        </Field>}
        <Field label={Q.filters.from}><DateInput value={start} onChange={(e) => setStart(e.target.value)} /></Field>
        <Field label={Q.filters.to}><DateInput value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
      </div>

      {!records.data ? <Loading error={records.error} /> : !records.data.items.length ? <StaffEmpty title={Q.empty} /> : (
        <>
          <div className="se-foot">{Q.total(records.data.items.length, records.data.total)}</div>
          <div>
            <table className="st-table">
              <thead><tr>
                <th>{Q.cols.student}</th><th>{Q.cols.nid}</th><th>{Q.cols.item}</th><th>{Q.cols.subject}</th>
                <th>{Q.cols.date}</th><th>{kind === 'quiz' ? Q.cols.result : Q.cols.presence}</th><th>{Q.cols.file}</th>
              </tr></thead>
              <tbody>{paged.pageItems.map((r) => (
                <tr key={r.id}>
                  <td>{r.student}</td>
                  <td className="st-num" style={{ color: 'var(--d-text-3)' }}>{maskNationalId(r.national_id)}</td>
                  <td>{r.item}</td>
                  <td>{r.subject}</td>
                  <td className="st-num"><HDate d={r.date} /></td>
                  <td>{r.result === 'fail' ? <span className="tag bad">{Q.failed}</span> : r.present ? <span className="tag ok">{Q.present}</span> : <span className="tag bad">{Q.absent}</span>}</td>
                  <td style={{ color: 'var(--d-text-3)' }}>{r.filename ?? Q.manual}</td>
                </tr>
              ))}</tbody>
            </table>
            <StaffPager {...paged.pager} />
          </div>
        </>
      )}
    </div>
  )
}
