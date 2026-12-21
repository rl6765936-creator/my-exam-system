import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorText, post } from '../../api'
import { T } from '../../texts'
import { Field } from '../../ui'
import AuthLayout from './AuthLayout'

/** שכחתי סיסמה – צוות: קישור במייל. התשובה מהשרת זהה תמיד, ולכן מוצגת כמו שהיא (משימה 107). */
export default function ForgotPassword() {
  const [email, setEmail] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      const r = await post<{ message: string }>('/auth/reset-request', { email })
      setMsg(r.message)
    } catch (x) {
      setErr(errorText(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title={T.auth.forgotTitle}>
      {msg ? (
        <div className="sa-auth-note sa-auth-note-ok" role="status">{msg}</div>
      ) : (
        <form onSubmit={submit}>
          <p className="sa-auth-hint">{T.auth.forgotHint}</p>
          <Field label={T.auth.email}>
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" autoFocus />
          </Field>
          {err && <div className="sa-auth-note sa-auth-note-red" role="alert">{err}</div>}
          <button className="d-btn" disabled={busy || !email}>{T.auth.sendLink}</button>
        </form>
      )}
      <p className="sa-auth-hint">{T.auth.studentForgot}</p>
      <div className="sa-auth-links"><Link to="/">{T.auth.backToLogin}</Link></div>
    </AuthLayout>
  )
}
