import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { errorText, post } from '../../api'
import { T } from '../../texts'
import { Field, Icon } from '../../ui'
import AuthLayout from './AuthLayout'

/** הקישור מהמייל: /reset-password#token=... (החלק שאחרי # לא נשלח לשרת ולא נרשם בלוגים, החלטה 153). */
export function tokenFromHash(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, '')).get('token') || ''
}

export default function ResetPassword() {
  const loc = useLocation()
  const [token] = useState(() => tokenFromHash(loc.hash))
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (next !== again) return setErr(T.auth.mismatch)
    setBusy(true)
    setErr(null)
    try {
      await post('/auth/reset', { token, new_password: next })
      setDone(true)
      window.history.replaceState(null, '', window.location.pathname) // הקישור לא נשאר בשורת הכתובת
    } catch (x) {
      setErr(errorText(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title={T.auth.resetTitle}>
      {done ? (
        <div className="sa-auth-note sa-auth-note-ok" role="status">{T.auth.resetDone}</div>
      ) : !token ? (
        <div className="sa-auth-note sa-auth-note-red" role="alert">{T.auth.resetNoToken}</div>
      ) : (
        <form onSubmit={submit}>
          <Field label={T.auth.newPassword}>
            <input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" autoFocus />
          </Field>
          <Field label={T.auth.repeatPassword}>
            <input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" />
          </Field>
          {err && <div className="sa-auth-note sa-auth-note-red" role="alert"><Icon name="lock" /> <span>{err}</span></div>}
          <button className="d-btn" disabled={busy || !next || !again}>{T.auth.save}</button>
        </form>
      )}
      <div className="sa-auth-links">
        <Link to="/">{T.auth.backToLogin}</Link>
        {!done && <Link to="/forgot-password">{T.auth.forgot}</Link>}
      </div>
    </AuthLayout>
  )
}
