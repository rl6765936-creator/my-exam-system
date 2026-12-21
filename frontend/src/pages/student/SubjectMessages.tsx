// STUB: כפתור/אזור "הודעות מהמרכזות" בלוח. הגרסה האמיתית (כפתור על מרקר, חלונית ו"ראיתי") נבנית במשימה נפרדת
// ותחליף את הקובץ הזה; עד אז מוצג התוכן הקיים של הדף. בהתנגשות מיזוג – לקחת את הגרסה האחרת.
import { useApi } from '../../hooks'
import { T } from '../../texts'

type SubjectMessage = { coordinator: string; subjects: string[]; message: string }

/** המסרים הקבועים של מרכזות המקצועות שלה (U2). נטען בנפרד, ובלי מסרים לא מוצג כלום. */
export function SubjectMessagesButton() {
  const { data: messages } = useApi<SubjectMessage[]>('/me/subject-messages')
  if (!Array.isArray(messages) || messages.length === 0) return null
  return (
    <section className="d-card d-msgs" aria-labelledby="subject-messages">
      <h2 id="subject-messages" className="d-tag d-tag-blue">{T.subjectMessages.title}</h2>
      <div className="d-msgs-list">
        {messages.map((m) => (
          <div key={m.coordinator} className="d-msg">
            <span className="d-msg-from">{T.subjectMessages.from(m.coordinator, m.subjects)}:</span> <span style={{ whiteSpace: 'pre-line' }}>{m.message}</span>
          </div>
        ))}
      </div>
    </section>
  )
}
