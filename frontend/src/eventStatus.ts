// סטטוסי אירוע (אפיון טכנולוגי §4.3, מכונת המצבים ב-UML §10.1). המעברים עצמם נאכפים בשרת (models.Event).
import { T } from './texts'

export const EVENT_STATUSES = ['draft', 'pending_approval', 'published', 'rejected', 'expired', 'cancelled'] as const
export type EventStatus = (typeof EVENT_STATUSES)[number]

/** סטטוסים שלפני פרסום: עריכה מלאה ומחיקה (אחרי פרסום – רק ביטול). */
export const BEFORE_PUBLISH: readonly string[] = ['draft', 'pending_approval', 'rejected', 'expired']

export const canDeleteEvent = (status: string) => BEFORE_PUBLISH.includes(status)

/** מחלקת ה-CSS של תגית הסטטוס. */
export function eventStatusTag(status: string): string {
  if (status === 'published') return 'tag ok'
  if (status === 'pending_approval') return 'tag mark'
  if (status === 'draft') return 'tag dashed'
  return 'tag bad'
}

/** ההודעה אחרי שמירת אירוע, לפי הסטטוס שהשרת החזיר. */
export function savedEventMessage(status: string): string {
  if (status === 'draft') return T.events.savedDraft
  if (status === 'pending_approval') return T.events.savedPending
  return T.events.savedPublished
}
