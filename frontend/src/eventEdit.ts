// תיקון פרטים אחרי הפרסום (E6, #155; עסקי §5.1.5). אותה רשימת שדות כמו services/event_edit.EDITABLE בשרת.

export const EDITABLE = ['title', 'description', 'duration_minutes', 'teacher_name', 'internal_notes', 'time'] as const
export type EditableField = (typeof EDITABLE)[number]
export type DetailsForm = Record<EditableField, string>

type EventLike = Partial<Record<EditableField, string | number | null>>

/** ערכי הטופס ההתחלתיים מתוך האירוע (ריק = ""). */
export function detailsForm(e: EventLike): DetailsForm {
  const out = {} as DetailsForm
  for (const f of EDITABLE) out[f] = e[f] === null || e[f] === undefined ? '' : String(e[f])
  return out
}

/** גוף הבקשה: רק השדות ששונו. שדה שרוקן נשלח כ-null (מנקה שדה רשות), משך כמספר. */
export function changedDetails(original: DetailsForm, form: DetailsForm): Record<string, string | number | null> {
  const out: Record<string, string | number | null> = {}
  for (const f of EDITABLE) {
    const v = form[f].trim()
    if (v === original[f].trim()) continue
    if (!v) out[f] = null
    else out[f] = f === 'duration_minutes' ? Number(v) : v
  }
  return out
}
