import { useEffect, useState } from 'react'
import { API } from '../api'

type State = 'checking' | 'ok' | 'down'

const TEXT: Record<State, string> = {
  checking: 'בדיקת חיבור לשרת…',
  ok: 'השרת פעיל',
  down: 'אין חיבור לשרת',
}

/** מצב השרת לפי נקודת הקצה /health. מוצג בדף הכניסה. */
export default function HealthStatus() {
  const [state, setState] = useState<State>('checking')

  useEffect(() => {
    let alive = true
    fetch(`${API}/health`)
      .then(async (r) => (r.ok && (await r.json())?.status === 'ok' ? 'ok' : 'down'))
      .catch(() => 'down' as const)
      .then((s) => alive && setState(s))
    return () => {
      alive = false
    }
  }, [])

  return (
    <div className="faint" role="status" data-state={state}>
      {TEXT[state]}
    </div>
  )
}
