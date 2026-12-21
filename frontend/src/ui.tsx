import { createContext, useContext, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { errorText } from './api'
import { T } from './texts'

/* ---------- סוגי אירועים ---------- */
export const EV_TYPES: Record<string, { label: string; color: string }> = {
  internal_exam: { label: 'מבחן פנימי', color: '#1f5e4e' },
  external_exam: { label: 'מבחן חיצוני', color: '#a8382a' },
  submission: { label: 'הגשה', color: '#7d6208' },
  project: { label: 'פרויקט', color: '#6d3b5e' },
  trip: { label: 'טיול', color: '#2d6f86' },
  activity: { label: 'פעילות', color: '#4f6c24' },
}
export const EXAM_TYPES = ['internal_exam', 'external_exam']

/* ---------- אייקונים (SVG בעבודת יד, קו 2px) ---------- */
const P: Record<string, ReactNode> = {
  exam: <><rect x="5" y="3" width="14" height="18" /><path d="M8 8h8M8 12h8M8 16h4" /></>,
  external: <><rect x="5" y="3" width="14" height="18" /><path d="M9 9l6 6M15 9l-6 6" /></>,
  submission: <><path d="M4 14v6h16v-6" /><path d="M12 3v12M7 8l5-5 5 5" /></>,
  project: <><path d="M3 20h18M6 20V9l6-5 6 5v11" /><path d="M10 20v-5h4v5" /></>,
  trip: <><path d="M3 20l6-11 4 6 3-4 5 9z" /><circle cx="17" cy="6" r="2" /></>,
  activity: <><circle cx="12" cy="12" r="8" /><path d="M12 7v5l3 3" /></>,
  approval: <><path d="M4 12l5 5L20 6" /></>,
  postpone: <><path d="M4 12h12M12 7l5 5-5 5" /><path d="M20 4v16" /></>,
  list: <><path d="M8 6h12M8 12h12M8 18h12" /><path d="M3 6h1M3 12h1M3 18h1" /></>,
  eligibility: <><circle cx="9" cy="8" r="3.5" /><path d="M3 20c0-4 3-6 6-6s6 2 6 6" /><path d="M16 11l2 2 4-4" /></>,
  exception: <><path d="M12 3l10 18H2z" /><path d="M12 10v5M12 18v.5" /></>,
  draft: <><path d="M4 20h4L19 9l-4-4L4 16z" /><path d="M13 7l4 4" /></>,
  form: <><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /><path d="M9 13h6M9 17h6" /></>,
  import_clash: <><path d="M4 7h10M4 12h7M4 17h10" /><path d="M16 10l5 5M21 10l-5 5" /></>,
  bell: <><path d="M6 17V11a6 6 0 0112 0v6l2 2H4z" /><path d="M10 21h4" /></>,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
  plus: <><path d="M12 5v14M5 12h14" /></>,
  phone: <><path d="M5 4h4l2 5-3 2a11 11 0 005 5l2-3 5 2v4a2 2 0 01-2 2C10 21 3 14 3 6a2 2 0 012-2z" /></>,
  print: <><path d="M7 9V3h10v6" /><rect x="3" y="9" width="18" height="8" /><path d="M7 14h10v7H7z" /></>,
  lock: <><rect x="5" y="11" width="14" height="10" /><path d="M8 11V7a4 4 0 018 0v4" /></>,
  moved: <><path d="M4 8h13l-4-4M20 16H7l4 4" /></>,
  makeup: <><path d="M4 4v6h6" /><path d="M5 15a8 8 0 102-9L4 10" /></>,
  file: <><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /></>,
  holiday: <><path d="M12 3v18M5 8h14M7 13h10" /></>,
  out: <><path d="M14 4h6v16h-6" /><path d="M10 12H3M6 8l-4 4 4 4" /></>,
  gear: <><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2" /></>,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21c0-5 4-7 8-7s8 2 8 7" /></>,
}
export function Icon({ name, size }: { name: string; size?: number }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="square"
      style={size ? { width: size, height: size } : undefined} aria-hidden>
      {P[name] ?? P.exam}
    </svg>
  )
}
export const typeIcon = (t: string) =>
  ({ internal_exam: 'exam', external_exam: 'external', submission: 'submission', project: 'project', trip: 'trip', activity: 'activity' } as Record<string, string>)[t] || 'exam'

export function TypeTag({ type, label }: { type: string; label?: string }) {
  const t = EV_TYPES[type]
  return (
    <span className="tag" style={{ borderColor: t?.color, color: t?.color, background: '#fff' }}>
      <Icon name={typeIcon(type)} /> {label || t?.label || type}
    </span>
  )
}

/* ---------- הודעות קופצות ---------- */
type Toast = { id: number; text: string; bad?: boolean }
const ToastCtx = createContext<(text: string, bad?: boolean) => void>(() => {})
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const push = (text: string, bad = false) => {
    const id = Date.now() + Math.random()
    setItems((x) => [...x, { id, text, bad }])
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), bad ? 6500 : 3500)
  }
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toast-wrap" aria-live="polite" aria-atomic="false">
        {items.map((t) => (
          <div key={t.id} className={'toast' + (t.bad ? ' bad' : '')} role={t.bad ? 'alert' : 'status'}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}
export const useToast = () => useContext(ToastCtx)

/** מריץ פעולה מול השרת ומציג הודעה. מחזיר את התוצאה או undefined אם נכשלה. */
export function useAct() {
  const toast = useToast()
  return async function act<T>(f: () => Promise<T>, okText?: string): Promise<T | undefined> {
    try {
      const r = await f()
      if (okText) toast(okText)
      return r
    } catch (e) {
      toast(errorText(e), true)
      return undefined
    }
  }
}

/**
 * נעילה בזמן שליחה (FIX53, החלטה 1223): once(f) מריצה את f, ומתעלמת מלחיצה נוספת עד שהיא מסתיימת.
 * ה-ref חוסם גם לחיצה שנייה שמגיעה לפני שהכפתור הספיק להינעל; busy משמש ל-disabled.
 */
export function useOnce(): [boolean, <T>(f: () => Promise<T>) => Promise<T | undefined>] {
  const [busy, setBusy] = useState(false)
  const running = useRef(false)
  const once = async <T,>(f: () => Promise<T>) => {
    if (running.current) return undefined
    running.current = true
    setBusy(true)
    try {
      return await f()
    } finally {
      running.current = false
      setBusy(false)
    }
  }
  return [busy, once]
}

/* ---------- רכיבים ---------- */
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** חלונית: מוכרזת כדיאלוג מודאלי עם שם, הפוקוס נכנס אליה, Tab נשאר בתוכה, Escape סוגר, והפוקוס חוזר למי שפתח (נגישות, S3 #169). */
export function Modal({ title, onClose, children, wide, className }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean; className?: string }) {
  const titleId = useId()
  const box = useRef<HTMLDivElement>(null)
  // מי שפתח נקבע בעיבוד הראשון: עד ה-effect שדה עם autoFocus כבר לקח את הפוקוס (FIX303, #235)
  const [opener] = useState(() => document.activeElement as HTMLElement | null)
  useEffect(() => {
    // הפוקוס על החלונית עצמה: קורא המסך מכריז את שמה, ו-Tab הבא מגיע לכפתור הסגירה. אבל לא גונבים אותו משדה
    // בפנים שביקש autoFocus
    if (box.current && !box.current.contains(document.activeElement)) box.current.focus()
    return () => { if (opener && opener.isConnected) opener.focus() }
  }, [opener])
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.stopPropagation(); onClose(); return }
    if (e.key !== 'Tab' || !box.current) return
    const els = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
    if (!els.length) return
    const [a, z] = [els[0], els[els.length - 1]]
    if (e.shiftKey && (document.activeElement === a || document.activeElement === box.current)) { e.preventDefault(); z.focus() }
    else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus() }
  }
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={'modal' + (wide ? ' wide' : '') + (className ? ' ' + className : '')} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} ref={box} onKeyDown={onKey}>
        <div className="modal-head">
          <h2 id={titleId}>{title}</h2>
          <button className="x" onClick={onClose} aria-label="סגירה">×</button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  )
}

/** שדה עם שם. כשהתוכן הוא Seg או כמה תיבות סימון צריך as="group": בתוך <label> לחיצה על השם מפעילה את הפקד הראשון (החלטה 1211). */
export function Field({ label, hint, children, className, required, error, as = 'label' }: {
  label: string; hint?: string; children: ReactNode; className?: string; required?: boolean; error?: string; as?: 'label' | 'group'
}) {
  const id = useId()
  const cls = 'field ' + (className || '') + (error ? ' has-error' : '')
  const body = (
    <>
      <span id={id}>{label}{required && <b className="req" title="שדה חובה"> *</b>}</span>
      {children}
      {error ? <small className="err" role="alert">{error}</small> : hint && <small id={`${id}-hint`}>{hint}</small>}
    </>
  )
  if (as === 'group')
    return <div className={cls} role="group" aria-labelledby={id} aria-describedby={hint && !error ? `${id}-hint` : undefined}>{body}</div>
  return <label className={cls}>{body}</label>
}

export function Seg<T extends string | number>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map(([v, l]) => (
        <button key={String(v)} type="button" className={v === value ? 'on' : ''} aria-pressed={v === value} onClick={() => onChange(v)}>{l}</button>
      ))}
    </div>
  )
}

export function Loading({ error }: { error?: string | null }) {
  if (error) return <div className="note bad" role="alert">{error}</div>
  return <div className="empty" role="status">{T.app.loading}</div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>
}

/** איור לכותרת העמוד לפי סוג העמוד (לוחות ותאריכים, אישורים והגדרות, ושאר העמודים). */
function pageArt(path: string): string {
  if (/board|calendar|events|year|slots|makeup-sessions|quiz/.test(path)) return 'calendar'
  if (/approv|request|postpone|eligib|debts|clash|import|admin|settings/.test(path)) return 'checklist'
  return 'books'
}

export function PageHead({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  // הנתיב נקרא מכתובת הדפדפן ולא מ-useLocation, כדי שהרכיב יעבוד גם מחוץ לנתב (למשל בבדיקות)
  const path = typeof window === 'undefined' ? '' : window.location.pathname
  return (
    <div className="page-head" data-art={pageArt(path)}>
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {children && <div className="row wrap">{children}</div>}
    </div>
  )
}

/** תיבת נימוק: אי אפשר לשלוח בלי טקסט. */
export function ReasonBox({ label = 'סיבה', onSend, onCancel, sendText = 'שליחה', danger, checkLabel }: {
  label?: string; onSend: (text: string, checked: boolean) => void | Promise<void>; onCancel: () => void; sendText?: string; danger?: boolean
  /** תיבת סימון אופציונלית מתחת לטקסט (למשל "להציג את הנימוק לתלמידה"). הערך עובר כפרמטר השני של onSend */
  checkLabel?: string
}) {
  const [t, setT] = useState('')
  const [checked, setChecked] = useState(false)
  const [busy, setBusy] = useState(false)
  const sending = useRef(false)
  // הכפתור ננעל עד שהשליחה מסתיימת, כדי שלחיצה כפולה לא תשלח את ההערה פעמיים (FIX30)
  const send = async () => {
    if (sending.current) return
    sending.current = true
    setBusy(true)
    try {
      await onSend(t.trim(), checked)
    } finally {
      sending.current = false
      setBusy(false)
    }
  }
  return (
    <div className="stack-sm" style={{ marginTop: 8 }}>
      <Field label={label}>
        <textarea value={t} onChange={(e) => setT(e.target.value)} autoFocus />
      </Field>
      {checkLabel && (
        <label className="row" style={{ gap: 6 }}>
          <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} /> {checkLabel}
        </label>
      )}
      <div className="row">
        <button className={'btn sm ' + (danger ? 'danger' : 'primary')} disabled={busy || !t.trim()} onClick={send}>{sendText}</button>
        <button className="btn sm ghost" onClick={onCancel}>ביטול</button>
      </div>
    </div>
  )
}

export function Tabs<T extends string>({ value, tabs, onChange }: { value: T; tabs: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="tabs">
      {tabs.map(([k, l]) => (
        <button key={k} className={k === value ? 'on' : ''} aria-pressed={k === value} onClick={() => onChange(k)}>{l}</button>
      ))}
    </div>
  )
}

export function LoadBar({ level }: { level: number }) {
  return <div className={`loadbar lv${level}`} title={['פנוי', 'עומס קל', 'עומס בינוני', 'עומס כבד'][level]}><i /></div>
}

export function Phone({ n }: { n?: string | null }) {
  if (!n) return null
  return <span className="num" style={{ whiteSpace: 'nowrap' }}><Icon name="phone" /> {n}</span>
}
