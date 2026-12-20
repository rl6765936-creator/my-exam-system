// שכבת תקשורת עם השרת. הטוקן נשמר ב-localStorage ונשלח בכותרת Authorization.
// שגיאות מהשרת מגיעות בפורמט {code, message_he, details}, ומוצגות למשתמשת מתוך message_he.
import type { components } from './generated/api-schema'
import { setRestDay } from './restDay'
import { T } from './texts'

// ב-Render המשתנה מגיע כשם מארח בלבד (בלי https://), לכן משלימים את הפרוטוקול.
const RAW = ((import.meta.env.VITE_API_URL as string | undefined) || 'http://localhost:8000').replace(/\/$/, '')
export const API = RAW.startsWith('http') ? RAW : `https://${RAW}`

const TOKEN_KEY = 'exam_token'
export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY))

/** גוף שגיאה מהשרת: {code, message_he, details}. הטיפוס נוצר מה-OpenAPI (npm run gen:api). */
export type ApiErrorBody = components['schemas']['ErrorOut']

export class ApiError extends Error {
  status: number
  code: string
  details: unknown
  constructor(status: number, message: string, code = 'error', details: unknown = null) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

/** ממיר תשובת שגיאה ל-ApiError. ההודעה למשתמשת נלקחת מ-message_he. */
export async function toApiError(res: Response): Promise<ApiError> {
  const fallback = res.status >= 500 ? T.errors.server : T.errors.status(res.status)
  let body: Partial<ApiErrorBody> | null = null
  try {
    body = await res.json()
  } catch {}
  if (body && typeof body.message_he === 'string' && body.message_he) {
    if (body.code === 'rest_day') setRestDay(body.message_he)
    return new ApiError(res.status, body.message_he, body.code || 'error', body.details ?? null)
  }
  return new ApiError(res.status, fallback, res.status >= 500 ? 'server_error' : 'error')
}

/** הטקסט שמוצג למשתמשת עבור שגיאה: message_he מהשרת, או הודעה כללית בעברית. */
export const errorText = (e: unknown): string => (e instanceof ApiError && e.message ? e.message : T.errors.generic)

/** fetch שמחזיר שגיאה בעברית גם כשאין חיבור לשרת. */
async function send(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init)
  } catch {
    throw new ApiError(0, T.errors.network, 'network')
  }
}

let onUnauthorized: () => void = () => {}
export const setUnauthorizedHandler = (f: () => void) => (onUnauthorized = f)

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  const t = getToken()
  if (t) headers.Authorization = `Bearer ${t}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  const res = await send(`${API}/api${path}`, { method: opts.method || (body ? 'POST' : 'GET'), headers, body })
  if (res.status === 401 && t) onUnauthorized()
  if (!res.ok) throw await toApiError(res)
  const ct = res.headers.get('content-type') || ''
  return (ct.includes('application/json') ? res.json() : (res as unknown)) as T
}

export const post = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: 'POST', body })
export const put = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: 'PUT', body })
export const patch = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: 'PATCH', body })
export const del = <T = any>(path: string) => api<T>(path, { method: 'DELETE' })

/** הורדת קובץ (Excel / PDF) עם הטוקן. */
export async function download(path: string, filename: string) {
  const res = await send(`${API}/api${path}`, { headers: { Authorization: `Bearer ${getToken()}` } })
  if (!res.ok) throw await toApiError(res)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

/** הורדת קובץ שהועלה: השרת בודק הרשאה ומחזיר קישור חתום לזמן קצר, והדפדפן מוריד ממנו (אפיון טכנולוגי §8.3). */
export async function downloadFile(fileId: number) {
  const link = await api<{ url: string; name: string }>(`/files/${fileId}/url`)
  const a = document.createElement('a')
  a.href = link.url.startsWith('http') ? link.url : `${API}${link.url}`
  a.download = link.name
  a.rel = 'noopener'
  a.click()
  return link
}
