import type { ReactNode } from 'react'
import { T } from '../../texts'
import '../../design-staff-admin.css'

/** מסגרת למסכי התחברות ואיפוס (מחוץ למעטפת המערכת): אותה שפה כמו מסך הכניסה, דף לבן על רקע חם. */
export default function AuthLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="sa-auth">
      <div className="sa-auth-sheet">
        <div className="sa-auth-eyebrow">{T.staffAdmin.authBrand}</div>
        <h1>{title}</h1>
        {children}
      </div>
    </div>
  )
}
