import type { ReactNode } from 'react'

/** מסגרת למסכי התחברות ואיפוס (מחוץ למעטפת המערכת). */
export default function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="login">
      <div className="login-form" style={{ margin: '0 auto' }}>
        <div className="card stack">
          <h2>{title}</h2>
          {children}
        </div>
      </div>
    </div>
  )
}
