// "טופל" על התראה שדורשת טיפול (משימה 015, החלטה 144). נפרד מ"נקראה": בלי סימון, ההתראה חוזרת
// בסיכום היומי. השרת בודק שרק בעלת ההתראה מסמנת.
import { useState, type MouseEvent } from 'react'
import { post } from '../api'
import { T } from '../texts'
import { useAct } from '../ui'

type Props = { id: number; needsAction?: boolean; handledAt?: string | null; onDone: () => void }

export function HandledButton({ id, needsAction, handledAt, onDone }: Props) {
  const act = useAct() // שגיאה מהשרת מוצגת בהודעה (FIX31, #282). קודם היא נבלעה והכפתור פשוט חזר
  const [busy, setBusy] = useState(false)
  if (!needsAction) return null
  if (handledAt) return <span className="tag">{T.app.handledDone}</span>
  const click = async (e: MouseEvent) => {
    e.stopPropagation()
    setBusy(true)
    try {
      if (await act(async () => { await post(`/me/notifications/${id}/handled`); return true })) onDone()
    } finally {
      setBusy(false)
    }
  }
  return <button className="btn sm" disabled={busy} onClick={click} title={T.app.handledHint}>{T.app.handled}</button>
}
