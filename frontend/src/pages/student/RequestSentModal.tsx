import { Modal } from '../../ui'
import '../../design-postpone.css'

/** חלונית "הבקשה נשלחה" (V5): כותרת, טקסט וכפתור "הבנתי" עם פוקוס. הטקסטים מהמסך שקורא לה (דחייה או השלמה). */
export function RequestSentModal({ title, body, ok, onClose }: { title: string; body: string; ok: string; onClose: () => void }) {
  return (
    <Modal title={title} onClose={onClose} className="pp-sent">
      <div className="stack">
        <p>{body}</p>
        <button className="d-btn" autoFocus onClick={onClose}>{ok}</button>
      </div>
    </Modal>
  )
}
