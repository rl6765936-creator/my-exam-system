// עוזרת חכמה לצוות (POST /api/assistant, החלטה 1740): מה חוזר מהשרת, ואיך הוא עובר לדף שנפתח.
// הערכים עוברים ב-state של הניווט (לא בכתובת), כמו prefill בחיפוש המהיר. העוזרת לא שומרת כלום: הטופס שומר בלחיצה.
import type { EventFormValues } from './eventForm'
import type { components } from './generated/api-schema'

export type AssistantPrefill = components['schemas']['AssistantPrefill']
export type AssistantReply = components['schemas']['AssistantOut']
// השיחה ליצירת אירוע (POST /api/assistant/event-step): הערכים שנאספו, והשאלה הבאה או הסיכום
export type EventStep = components['schemas']['EventStepOut']
export type EventValues = components['schemas']['EventValues']
export type StepField = components['schemas']['Ask']['field']
export type StepOption = components['schemas']['Option']
// מקצוע / קבוצה שנכתבו במשפט הראשון ולא הותאמו בדיוק: עוברים בכל צעד, והשרת מתאים (החלטה 1741)
export type Said = components['schemas']['Said']

/** said לבקשה: רק שדות עם ערך. ריק – undefined (ואז השדה לא נשלח). */
export function saidToSend(s: Said | null | undefined): Said | undefined {
  const out = Object.fromEntries(Object.entries(s ?? {}).filter(([, v]) => typeof v === 'string' && v.trim()))
  return Object.keys(out).length ? out : undefined
}

/** מה שעובר לדף ב-state: `prefill` (מחרוזת, כמו בחיפוש המהיר), ערכי הטופס, ושורת הסיכום. */
export type AssistantState = {
  prefill?: string
  assistantEvent?: AssistantPrefill
  assistantSummary: { message: string; filled: string[]; missing: string[] }
  assistantScroll?: boolean // טופס האירוע: גלילה לכפתור "בדיקה ופרסום"
}

export function navState(r: AssistantReply): AssistantState {
  const st: AssistantState = { assistantSummary: { message: r.message, filled: r.filled, missing: r.missing } }
  if (r.prefill?.search) st.prefill = r.prefill.search
  if (r.action === 'create_event' && r.prefill) st.assistantEvent = r.prefill
  return st
}

/** הערכים מהמשפט הראשון (prefill של create_event) – נקודת ההתחלה של השיחה. */
export function startValues(p: AssistantPrefill | null | undefined): EventValues {
  const { search, ...rest } = p ?? {}
  void search // החיפוש שייך לתלמידה, לא לאירוע
  return rest
}

const FORM_KEYS = ['type', 'title', 'subject_id', 'group', 'date', 'time', 'duration_hours', 'teacher_name', 'description'] as const

/** ממלא בטופס רק את מה שהעוזרת מילאה. שאר השדות (ברירות המחדל) לא משתנים. */
export function applyAssistantPrefill(f: EventFormValues, p: AssistantPrefill | null | undefined): EventFormValues {
  if (!p) return f
  const out: EventFormValues = { ...f }
  for (const k of FORM_KEYS) {
    const v = p[k]
    if (v !== null && v !== undefined && v !== '') (out as Record<string, unknown>)[k] = v
  }
  return out
}
