import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { canAccess } from '../access'
import { ApiError, errorText } from '../api'
import { useAuth } from '../auth'
import { T } from '../texts'
import HealthStatus from '../components/HealthStatus'
import { useInstitutionName } from '../institution'
import '../design-login.css'

// משתמשות הדמו (נוצרות ב-seed). הסיסמה של כולן: demo1234 אלא אם הוגדר אחרת בשרת.
const DEMO: [string, string][] = T.login.demoUsers

export default function Login() {
  const { login } = useAuth()
  const nav = useNavigate()
  const { pathname } = useLocation()
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [locked, setLocked] = useState(false)
  const [busy, setBusy] = useState(false)
  const org = useInstitutionName() // U16: שם הסמינר מההגדרות, ואם ריק – "מערכת המבחנים" כמו היום

  const submit = async (e?: React.FormEvent, user = u, pass = p) => {
    e?.preventDefault()
    setBusy(true)
    setErr(null)
    setLocked(false)
    try {
      // הכתובת נשארת מהמשתמשת הקודמת (יציאה וכניסה כתפקיד אחר, או פקיעת כניסה): אם היא לא שלה, ישר למסך הבית שלה, בלי הודעת "אין הרשאה"
      await login(user, pass, (me) => { if (pathname !== '/' && !canAccess(me, pathname)) nav('/', { replace: true }) })
    } catch (x) {
      // נעילה אחרי ניסיונות כושלים (משימה 107): ההודעה מהשרת, עם כותרת משלה
      setLocked(x instanceof ApiError && x.code === 'account_locked')
      setErr(errorText(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="dl-login">
      <section className="dl-art d-paper">
        <div className="d-margin-line" />
        <div className="dl-eyebrow" data-testid="login-org">{org || T.login.eyebrow}</div>
        <h2 className="dl-hero">{T.login.heroLine1}<br /><span className="d-mark">{T.login.heroLine2}</span></h2>
        <p className="dl-hero-text">{T.login.heroText}</p>
      </section>
      <section className="dl-form">
        <h1>{T.login.title}</h1>
        <form onSubmit={submit} className="dl-fields">
          <label htmlFor="login-user" className="dl-label dl-label-hint">{T.login.userLabel}</label>
          <div id="login-user-hint" className="dl-hint">{T.login.userHint}</div>
          <input id="login-user" className="d-field" type="text" value={u} onChange={(e) => setU(e.target.value)} autoFocus autoComplete="username" aria-describedby="login-user-hint" style={{ marginBottom: 16 }} />
          <label htmlFor="login-pass" className="dl-label">{T.login.password}</label>
          <input id="login-pass" className="d-field" type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" />
          <div className="dl-err" aria-live="polite">
            {err && (
              <div role="alert">{locked && <b>{T.auth.locked}. </b>}{err}</div>
            )}
          </div>
          <button className="d-btn dl-submit" disabled={busy || !u || !p}>{T.login.submit}</button>
        </form>
        <Link to="/forgot-password" className="d-link dl-forgot">{T.auth.forgot}</Link>
        <div className="dl-extra">
        <HealthStatus />
        <div className="d-note dl-forgot-note">{T.auth.studentForgot}</div>
        <details className="dl-demo">
          <summary>{T.login.demoHint}</summary>
          <div className="dl-demo-users">
            {DEMO.map(([name, label]) => (
              <button key={name} type="button" onClick={() => { setU(name); setP('demo1234'); submit(undefined, name, 'demo1234') }}>
                {label}
              </button>
            ))}
          </div>
        </details>
        </div>
      </section>
    </div>
  )
}
