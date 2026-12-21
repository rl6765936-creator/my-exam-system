// מסך "תיקון פרטים" אחרי הפרסום (E6, #155; עסקי §5.1.5, §12 #8): רק השדות המותרים, ותיבת
// "לעדכן את התלמידות" מסומנת כברירת מחדל. השרת אוכף את אותה רשימה (services/event_edit.py).
import { useState } from 'react'
import { api } from '../api'
import { changedDetails, detailsForm, type DetailsForm } from '../eventEdit'
import { Field, Modal, useAct, useToast } from '../ui'
import { T } from '../texts'
import '../design-staff-makeups.css'

export function EditDetails({ e, onClose }: { e: any; onClose: () => void }) {
  const act = useAct()
  const toast = useToast()
  const [original] = useState<DetailsForm>(() => detailsForm(e))
  const [f, setF] = useState<DetailsForm>(original)
  const [notifyStudents, setNotify] = useState(true)
  const [busy, setBusy] = useState(false)
  const L = T.eventEdit.fields
  const set = (k: keyof DetailsForm) => (x: { target: { value: string } }) => setF({ ...f, [k]: x.target.value })
  const save = async () => {
    const body = changedDetails(original, f)
    if (!Object.keys(body).length) { toast(T.eventEdit.nothing); return }
    setBusy(true)
    const r = await act(() => api(`/events/${e.id}/details`, { method: 'PATCH', body: { ...body, notify_students: notifyStudents } }), T.eventEdit.saved)
    setBusy(false)
    if (r) onClose()
  }
  return (
    <Modal title={`${T.eventEdit.title}: ${e.title}`} onClose={onClose}>
      <div className="stack">
        <div className="faint">{T.eventEdit.hint}</div>
        <div className="form-grid">
          <Field label={L.title} className="full" required><input className="st-input" type="text" value={f.title} onChange={set('title')} /></Field>
          <Field label={L.time} required><input className="st-input" type="time" value={f.time} onChange={set('time')} /></Field>
          <Field label={L.duration_minutes}><input className="st-input" type="number" min={0.25} step={0.25} value={f.duration_minutes} onChange={set('duration_minutes')} /></Field>
          <Field label={L.teacher_name}><input className="st-input" type="text" value={f.teacher_name} onChange={set('teacher_name')} /></Field>
          <Field label={L.description} className="full"><textarea className="st-textarea" value={f.description} onChange={set('description')} /></Field>
          <Field label={L.internal_notes} className="full"><textarea className="st-textarea" value={f.internal_notes} onChange={set('internal_notes')} /></Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={notifyStudents} onChange={(x) => setNotify(x.target.checked)} /> {T.eventEdit.notifyStudents}
        </label>
        {notifyStudents && <div className="faint">{T.eventEdit.notifyHint}</div>}
        <div className="st-modal-foot"><button className="st-btn st-btn-primary" disabled={busy || !f.title.trim() || !f.time} onClick={save}>{T.eventEdit.save}</button></div>
      </div>
    </Modal>
  )
}
