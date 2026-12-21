// עוזרת חכמה לצוות (POST /api/assistant, החלטה 1710): מה חוזר מהשרת, ואיך הוא עובר לדף שנפתח.
// הערכים עוברים ב-state של הניווט (לא בכתובת), כמו prefill בחיפוש המהיר. העוזרת לא שומרת כלום: הטופס שומר בלחיצה.
import type { EventFormValues } from './eventForm'
import type { components } from './generated/api-schema'

export type AssistantPrefill = components['schemas']['AssistantPrefill']
export type AssistantReply = components['schemas']['AssistantOut']

/** מה שעובר לדף ב-state: `prefill` (מחרוזת, כמו בחיפוש המהיר), ערכי הטופס, ושורת הסיכום. */
export type AssistantState = {
  prefill?: string
  assistantEvent?: AssistantPrefill
  assistantSummary: { message: string; filled: string[]; missing: string[] }
}

export function navState(r: AssistantReply): AssistantState {
  const st: AssistantState = { assistantSummary: { message: r.message, filled: r.filled, missing: r.missing } }
  if (r.prefill?.search) st.prefill = r.prefill.search
  if (r.action === 'create_event' && r.prefill) st.assistantEvent = r.prefill
  return st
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
