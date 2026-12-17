import { useState } from 'react'
import { errorText, post } from '../../api'
import { useAuth, type Me } from '../../auth'
import { T } from '../../texts'
import { Field, Icon } from '../../ui'
import AuthLayout from './AuthLayout'

/** החלפת סיסמה זמנית בכניסה הראשונה (משימה 107). עד ההחלפה זה המסך היחיד שנפתח. */
export default function ChangePassword() {
  const { replaceMe, logout } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (next !== again) return setErr(T.auth.mismatch)
    if (next === current) return setErr(T.auth.sameAsCurrent)
    setBusy(true)
    setErr(null)
    try {
      const r = await post<{ user: Me }>('/auth/change-password', { current_password: current, new_password: next })
      replaceMe(r.user)
    } catch (x) {
      setErr(errorText(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title={T.auth.changeTitle}>
      <div className="note">{T.auth.changeForcedNote}</div>
      <form className="stack" onSubmit={submit}>
        <Field label={T.auth.currentPassword}>
          <input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" autoFocus />
        </Field>
        <Field label={T.auth.newPassword}>
          <input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" />
        </Field>
        <Field label={T.auth.repeatPassword}>
          <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" />
        </Field>
        {err && <div className="note bad row top" role="alert"><Icon name="lock" /> <span>{err}</span></div>}
        <button className="btn primary big" disabled={busy || !current || !next || !again}>{T.auth.save}</button>
      </form>
      <button type="button" className="btn ghost" onClick={logout}>{T.app.logout}</button>
    </AuthLayout>
  )
}
