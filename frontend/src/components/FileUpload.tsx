import { useRef, useState } from 'react'
import { api } from '../api'
import { T } from '../texts'
import { Icon, useAct } from '../ui'

// אותם ערכים כמו ב-backend/app/config.py (max_upload_mb, upload_extensions). השרת הוא שבודק באמת;
// כאן רק כדי לחסוך העלאה שתיכשל.
export const MAX_UPLOAD_MB = 20
export const UPLOAD_EXTENSIONS = ['.pdf', '.docx', '.xlsx', '.png', '.jpg', '.jpeg', '.gif', '.webp']

/** מחזירה טקסט שגיאה, או null אם אפשר להעלות. */
export function checkFile(f: File, extensions: string[] = UPLOAD_EXTENSIONS): string | null {
  const dot = f.name.lastIndexOf('.')
  const ext = dot >= 0 ? f.name.slice(dot).toLowerCase() : ''
  if (!extensions.includes(ext)) return T.files.badType
  if (f.size === 0) return T.files.empty
  if (f.size > MAX_UPLOAD_MB * 1024 * 1024) return T.files.tooBig(MAX_UPLOAD_MB)
  return null
}

/** רכיב העלאה לשימוש חוזר: שולח את הקובץ בשדה file לנתיב שקיבל, ומחזיר את תשובת השרת. */
export default function FileUpload<R = unknown>({ path, onUploaded, extensions = UPLOAD_EXTENSIONS, label = T.files.choose,
  fields, hint = T.files.allowed(MAX_UPLOAD_MB), done = T.files.uploaded }: {
  path: string
  onUploaded?: (result: R) => void
  extensions?: string[]
  label?: string
  /** שדות נוספים שנשלחים עם הקובץ (למשל סוג הייבוא) */
  fields?: Record<string, string>
  hint?: string
  done?: string
}) {
  const act = useAct()
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const pick = async (f: File | undefined) => {
    if (input.current) input.current.value = ''
    if (!f) return
    const found = checkFile(f, extensions)
    const problem = found === T.files.badType && extensions !== UPLOAD_EXTENSIONS ? T.files.onlyTypes(extensions) : found
    setError(problem)
    if (problem) return
    const fd = new FormData()
    for (const [k, v] of Object.entries(fields ?? {})) fd.append(k, v)
    fd.append('file', f)
    setBusy(true)
    const r = await act(() => api<R>(path, { form: fd }), done)
    setBusy(false)
    if (r !== undefined) onUploaded?.(r)
  }

  return (
    <div className="file-upload">
      <label className={`btn sm${busy ? ' disabled' : ''}`}>
        <Icon name="file" /> {busy ? T.files.uploading : label}
        <input ref={input} type="file" hidden disabled={busy} accept={extensions.join(',')}
          onChange={(x) => pick(x.target.files?.[0])} />
      </label>
      <div className="faint">{hint}</div>
      {error && <div className="note bad" role="alert">{error}</div>}
    </div>
  )
}
