// שכבת תקשורת עם השרת. הטוקן נשמר ב-localStorage ונשלח בכותרת Authorization.
// ב-Render המשתנה מגיע כשם מארח בלבד (בלי https://), לכן משלימים את הפרוטוקול.
const RAW = ((import.meta.env.VITE_API_URL as string | undefined) || 'http://localhost:8000').replace(/\/$/, '')
export const API = RAW.startsWith('http') ? RAW : `https://${RAW}`

const TOKEN_KEY = 'exam_token'
export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY))

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

function detailText(d: unknown): string {
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return d.map((x: any) => x?.msg ?? String(x)).join(' · ')
  return 'שגיאה לא צפויה'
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
  const res = await fetch(`${API}/api${path}`, { method: opts.method || (body ? 'POST' : 'GET'), headers, body })
  if (res.status === 401 && t) onUnauthorized()
  if (!res.ok) {
    let msg = `שגיאה ${res.status}`
    try {
      msg = detailText((await res.json()).detail)
    } catch {}
    throw new ApiError(res.status, msg)
  }
  const ct = res.headers.get('content-type') || ''
  return (ct.includes('application/json') ? res.json() : (res as unknown)) as T
}

export const post = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: 'POST', body })
export const put = <T = any>(path: string, body: unknown = {}) => api<T>(path, { method: 'PUT', body })
export const del = <T = any>(path: string) => api<T>(path, { method: 'DELETE' })

/** הורדת קובץ (Excel / PDF) עם הטוקן. */
export async function download(path: string, filename: string) {
  const res = await fetch(`${API}/api${path}`, { headers: { Authorization: `Bearer ${getToken()}` } })
  if (!res.ok) {
    let msg = 'ההורדה נכשלה'
    try {
      msg = detailText((await res.json()).detail)
    } catch {}
    throw new ApiError(res.status, msg)
  }
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}
