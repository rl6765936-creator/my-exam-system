import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, errorText } from '../api'
import { useAuth } from '../auth'
import { T } from '../texts'
import HealthStatus from '../components/HealthStatus'
import { Field, Icon } from '../ui'

// משתמשות הדמו (נוצרות ב-seed). הסיסמה של כולן: demo1234 אלא אם הוגדר אחרת בשרת.
const DEMO: [string, string][] = [
  ['miriam', 'מרים · מרכזת חינוך מיוחד'],
  ['chana', 'חנה · מרכזת מחשבים וגרפיקה'],
  ['bracha', 'ברכה · מרכזת קודש'],
  ['esther', 'אסתר · מרכזת + מזכירה'],
  ['sara', 'שרה · מזכירה'],
  ['rivka', 'רבקה · מזכירה + תפקיד-על'],
  ['leah', 'לאה · תפקיד-על'],
  ['talmida', 'אסתי · תלמידה'],
  ['student39', 'חוה · בוגרת (חסומה)'],
]

export default function Login() {
  const { login } = useAuth()
  const [u, setU] = useState('')
  const [p, setP] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [locked, setLocked] = useState(false)
  const [busy, setBusy] = useState(false)

  const submit = async (e?: React.FormEvent, user = u, pass = p) => {
    e?.preventDefault()
    setBusy(true)
    setErr(null)
    setLocked(false)
    try {
      await login(user, pass)
    } catch (x) {
      // נעילה אחרי ניסיונות כושלים (משימה 107): ההודעה מהשרת, עם כותרת משלה
      setLocked(x instanceof ApiError && x.code === 'account_locked')
      setErr(errorText(x))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <div className="login-art">
        <div>
          <div className="stamp" style={{ color: 'var(--marker)', marginBottom: 26 }}>אב טיפוס</div>
          <h1>לוח מבחנים,<br />השלמות ובקשות</h1>
          <p style={{ fontSize: 21, maxWidth: 520, marginTop: 18, opacity: 0.9 }}>
            מרכזות קובעות מועדים בלי התנגשויות, המזכירות משבצות השלמות, והתלמידות רואות בדיוק מה מחכה להן השבוע.
          </p>
        </div>
        <svg viewBox="0 0 420 210" width="420" aria-hidden style={{ opacity: 0.95 }}>
          {Array.from({ length: 7 }).map((_, i) => (
            <g key={i} transform={`translate(${i * 58},0)`}>
              <rect x="2" y="2" width="52" height="200" fill="none" stroke="#eef2e8" strokeWidth="2" />
              <rect x="2" y="2" width="52" height="26" fill="#eef2e8" opacity=".18" />
              {i === 1 && <rect x="8" y="44" width="40" height="34" fill="#f2d64b" stroke="#1d2620" strokeWidth="2" />}
              {i === 3 && <rect x="8" y="90" width="40" height="34" fill="#f3f4ec" stroke="#1d2620" strokeWidth="2" />}
              {i === 4 && <path d="M2 30 L54 82 M2 60 L54 112 M2 90 L54 142" stroke="#a8382a" strokeWidth="3" opacity=".7" />}
              {i === 5 && <rect x="8" y="140" width="40" height="34" fill="none" stroke="#f2d64b" strokeWidth="2" strokeDasharray="5 4" />}
            </g>
          ))}
        </svg>
      </div>
      <div className="login-form">
        <div className="card stack">
          <h2>כניסה למערכת</h2>
          <HealthStatus />
          <form className="stack" onSubmit={submit}>
            <Field label="תעודת זהות או מייל" hint="תלמידה: מספר תעודת הזהות. צוות: כתובת המייל">
              <input type="text" value={u} onChange={(e) => setU(e.target.value)} autoFocus autoComplete="username" />
            </Field>
            <Field label="סיסמה">
              <input type="password" value={p} onChange={(e) => setP(e.target.value)} autoComplete="current-password" />
            </Field>
            {err && (
              <div className="note bad row top" role="alert">
                <Icon name="lock" /> <span>{locked && <b>{T.auth.locked}. </b>}{err}</span>
              </div>
            )}
            <button className="btn primary big" disabled={busy || !u || !p}>כניסה</button>
          </form>
          <div className="row spread">
            <Link to="/forgot-password">{T.auth.forgot}</Link>
            <span className="faint">{T.auth.studentForgot}</span>
          </div>
          <div>
            <div className="faint" style={{ marginBottom: 6 }}>משתמשות דמו (סיסמה: demo1234) – לחיצה נכנסת מיד:</div>
            <div className="demo-users">
              {DEMO.map(([name, label]) => (
                <button key={name} type="button" onClick={() => { setU(name); setP('demo1234'); submit(undefined, name, 'demo1234') }}>
                  {label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
