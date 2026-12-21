// U7 (#446): גרירת אירוע בלוח המרכזי ליום אחר. כל הלוגיקה כאן, בלי תלות במראה הלוח, כדי שאפשר יהיה לחבר
// אותה לכל עיצוב של הלוח: הרכיב מפזר את draggableProps על כרטיס האירוע ואת dropProps על תא היום.
// הבדיקה של כל יום היא הבדיקה היבשה הקיימת (POST /events/{id}/change-date/preview), עם השהיה קצרה ושמירה
// בזיכרון לכל אירוע ויום. השינוי עצמו לא נעשה כאן: בשחרור (או Enter במקלדת) נקרא onDrop, והחלונית שולחת
// לאותו מסלול של שינוי תאריך (change-date / chain).
import { useCallback, useEffect, useRef, useState } from 'react'
import type { DragEvent, KeyboardEvent } from 'react'
import { post, ApiError } from './api'
import { addDays, short } from './dates'
import { T } from './texts'
import './boardDrag.css'

/** מה שהלוח צריך לדעת על אירוע כדי לגרור אותו. */
export type Movable = { id: number; title: string; date: string; can_move?: boolean }

/** ok – אין התנגשות; warn – יש התנגשות או צריך אישור; bad – אסור (חג, שבת, יום חסום); checking – בבדיקה. */
export type Verdict = 'ok' | 'warn' | 'bad' | 'checking'

/** הזמן עד שבודקים יום שהסמן נח עליו (במילישניות). */
export const PREVIEW_DELAY = 150

/** תשובת הבדיקה היבשה. שדות שלא צריך לתצוגה נשארים בלי טיפוס. */
export type MovePreview = {
  rule_error?: string | null
  has_clash?: boolean
  needs_request?: boolean
  exceptional_day?: { message_he: string } | null
  [k: string]: any
}

/** הכרעה לפי תשובת הבדיקה היבשה. */
export function verdictOf(pv: MovePreview | undefined): Verdict {
  if (!pv) return 'checking'
  if (pv.rule_error) return 'bad'
  if (pv.has_clash || pv.needs_request || pv.exceptional_day) return 'warn'
  return 'ok'
}

/** הזזה במקלדת: בכיוון ימין-לשמאל חץ שמאלה הוא היום הבא. חץ למעלה ולמטה – שבוע. */
export function keyStep(key: string): number {
  return ({ ArrowLeft: 1, ArrowRight: -1, ArrowDown: 7, ArrowUp: -7 } as Record<string, number>)[key] ?? 0
}

type Options = {
  /** יום שבו המערכת לא פועלת (שבת, חג) – אדום בלי לשאול את השרת. */
  isOff: (day: string) => boolean
  /** שחרור על יום מותר: פותחים את חלונית האישור. */
  onDrop: (e: Movable, day: string, preview: MovePreview | undefined) => void
}

const MIME = 'application/x-exam-event'

export function useBoardDrag({ isOff, onDrop }: Options) {
  const [active, setActive] = useState<Movable | null>(null) // האירוע שנגרר (או שמוזז במקלדת)
  const [target, setTarget] = useState<string | null>(null) // היום שמתחת לסמן
  const [blocked, setBlocked] = useState<number | null>(null) // אירוע שניסו לגרור ואסור
  const [announce, setAnnounce] = useState('') // הודעה לקורא מסך (aria-live)
  const [, setTick] = useState(0)
  const cache = useRef(new Map<string, MovePreview>())
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const key = (eid: number, day: string) => `${eid}:${day}`

  const verdict = useCallback((day: string): Verdict | null => {
    if (!active || day === active.date) return null
    if (isOff(day)) return 'bad'
    return verdictOf(cache.current.get(key(active.id, day)))
  }, [active, isOff])

  // בדיקה יבשה ליום שמתחת לסמן, אחרי השהיה קצרה. יום שכבר נבדק לא נשלח שוב
  useEffect(() => {
    if (timer.current) clearTimeout(timer.current)
    if (!active || !target || target === active.date || isOff(target)) return
    const k = key(active.id, target)
    if (cache.current.has(k)) return
    const ev = active
    const day = target
    timer.current = setTimeout(() => {
      post<MovePreview>(`/events/${ev.id}/change-date/preview`, { date: day })
        .catch((x: ApiError) => ({ rule_error: x.message } as MovePreview))
        .then((pv) => { cache.current.set(k, pv); setTick((n) => n + 1) })
    }, PREVIEW_DELAY)
    return () => { if (timer.current) clearTimeout(timer.current) }
  }, [active, target, isOff])

  // הודעה לקורא מסך כשהיעד או ההכרעה משתנים (בעיקר להזזה במקלדת)
  const v = target ? verdict(target) : null
  useEffect(() => {
    if (active && target && v) setAnnounce(T.boardDrag.announce(short(target), T.boardDrag.verdict[v]))
  }, [active, target, v])

  const reset = () => { setActive(null); setTarget(null) }

  /** אחרי הזזה מוצלחת: מה שנבדק כבר לא נכון. */
  const clear = useCallback(() => { cache.current.clear(); reset() }, [])

  const finish = (e: Movable, day: string) => {
    const vv = isOff(day) ? 'bad' : verdictOf(cache.current.get(key(e.id, day)))
    if (day === e.date) { reset(); return }
    if (vv === 'bad') {
      setAnnounce(T.boardDrag.cannotThere)
      reset()
      return
    }
    reset()
    onDrop(e, day, cache.current.get(key(e.id, day)))
  }

  const refuse = (e: Movable) => {
    setBlocked(e.id)
    setAnnounce(T.boardDrag.cannotMove(e.title))
    setTimeout(() => setBlocked((b) => (b === e.id ? null : b)), 1500)
  }

  /** על כרטיס האירוע. */
  const draggableProps = (e: Movable) => ({
    draggable: true,
    'data-can-move': e.can_move ? 'true' : 'false',
    'data-move-blocked': blocked === e.id ? 'true' : undefined,
    'data-move-label': blocked === e.id ? T.boardDrag.cannotMoveShort : undefined,
    'aria-keyshortcuts': e.can_move ? 'Alt+ArrowLeft Alt+ArrowRight Alt+ArrowUp Alt+ArrowDown Enter Escape' : undefined,
    'data-dragging': active?.id === e.id ? 'true' : undefined,
    onDragStart: (x: DragEvent) => {
      if (!e.can_move) { x.preventDefault(); refuse(e); return }
      x.dataTransfer?.setData(MIME, String(e.id))
      if (x.dataTransfer) x.dataTransfer.effectAllowed = 'move'
      setActive(e)
      setTarget(null)
    },
    onDragEnd: () => reset(),
    onKeyDown: (x: KeyboardEvent) => {
      const step = x.altKey ? keyStep(x.key) : 0
      if (step) {
        x.preventDefault()
        if (!e.can_move) { refuse(e); return }
        const from = active?.id === e.id && target ? target : e.date
        setActive(e)
        setTarget(addDays(from, step))
        return
      }
      if (active?.id !== e.id || !target) return
      if (x.key === 'Enter') { x.preventDefault(); finish(e, target) }
      else if (x.key === 'Escape') { x.preventDefault(); reset(); setAnnounce(T.boardDrag.cancelled) }
    },
  })

  /** על תא היום. */
  const dropProps = (day: string) => ({
    'data-day': day,
    'data-drop': (active && target === day && verdict(day)) || undefined,
    onDragOver: (x: DragEvent) => {
      if (!active) return
      x.preventDefault() // בלי זה הדפדפן לא מאפשר שחרור
      const vv = verdict(day)
      if (x.dataTransfer) x.dataTransfer.dropEffect = vv === 'bad' ? 'none' : 'move'
      if (target !== day) setTarget(day)
    },
    onDrop: (x: DragEvent) => {
      if (!active) return
      x.preventDefault()
      finish(active, day)
    },
  })

  return { active, target, verdict, announce, draggableProps, dropProps, clear, cached: (eid: number, day: string) => cache.current.get(key(eid, day)) }
}
