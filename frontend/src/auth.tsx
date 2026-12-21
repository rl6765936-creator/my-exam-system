import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, ApiError, errorText, getToken, post, setToken, setUnauthorizedHandler } from './api'

export type Me = {
  id: number
  username: string
  full_name: string
  roles: string[]
  perms: string[]
  phone?: string
  student_id: number | null
  settings: Record<string, any>
  subjects: { id: number; name: string }[]
  specializations: { id: number; name: string; color: string }[]
  groups: { group_type: string; group_id: number | null; name: string }[]
  unavailable: { until: string; substitute: string } | null
  substituting: { name: string; until: string }[]
  student?: any
  secretary_phone: string
  /** שם הסמינר מהגדרות המערכת; ריק = לא הוגדר (U16, #457) */
  institution_name?: string
  postpone_reasons: string[]
  /** תווית עילה ← סוג פרטים (family_event / illness), מהשרת */
  postpone_detail_kinds?: Record<string, string>
  /** ניתוק אחרי חוסר פעילות, בדקות. רק לתלמידה (החלטה 92). */
  idle_logout_minutes?: number | null
  /** נכנסה עם סיסמה זמנית: חובה להחליף לפני כל דבר אחר (משימה 107). */
  must_change_password?: boolean
  /** מרכזת בכניסה הראשונה: עוד לא עברה על ההגדרות שלה (R2, #241). */
  coordinator_setup_needed?: boolean
}

type Ctx = {
  me: Me | null
  loading: boolean
  /** טעינת "מי אני" נכשלה בתקלה זמנית (רשת, שרת): הטוקן נשמר ואפשר לנסות שוב (החלטה 1210). */
  loadError?: string | null
  firstInYear: boolean
  /** שם השנה העברית של שנת הלימודים (למשל תשפ"ז), מהכניסה. FIX70 (#358) */
  schoolYearName?: string | null
  /** beforeEnter נקרא עם המשתמשת שנכנסה, רגע לפני שהמעטפת נטענת (מסך הכניסה משתמש בו כדי לא להשאיר כתובת של תפקיד אחר) */
  login: (u: string, p: string, beforeEnter?: (me: Me) => void) => Promise<void>
  logout: () => void
  refresh: () => Promise<void>
  /** עדכון "מי אני" אחרי פעולה שהחזירה אותו (למשל החלפת סיסמה). */
  replaceMe: (me: Me) => void
  has: (...roles: string[]) => boolean
}

export type Role = 'student' | 'coordinator' | 'secretary' | 'super_role'

/** האם למשתמשת יש אחד מהתפקידים. תפקיד-על אינו נחשב מזכירה (כמו ב-security.py בשרת). */
export function hasRole(me: Pick<Me, 'roles'> | null, ...roles: string[]): boolean {
  if (!me) return false
  const rs = new Set(me.roles)
  return roles.some((r) => rs.has(r))
}

export const AuthCtx = createContext<Ctx>(null as unknown as Ctx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(!!getToken())
  const [loadError, setLoadError] = useState<string | null>(null)
  const [firstInYear, setFirst] = useState(false)
  const [schoolYearName, setSchoolYearName] = useState<string | null>(null)

  const qc = useQueryClient()
  const logout = useCallback(() => {
    setToken(null)
    setMe(null)
    setLoadError(null)
    qc.clear() // מחשבים משותפים: נתונים של משתמשת אחת לא נשארים במטמון לבאה אחריה
  }, [qc])

  const refresh = useCallback(async () => {
    if (!getToken()) return
    try {
      setMe(await api<Me>('/me'))
      setLoadError(null)
    } catch (e) {
      // רק 401 אומר שהכניסה פגה. תקלת רשת, שגיאת שרת או שבת וחג (503) לא מוחקות את הטוקן
      if (e instanceof ApiError && e.status === 401) logout()
      else setLoadError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [logout])

  useEffect(() => {
    setUnauthorizedHandler(logout)
    refresh()
  }, [refresh, logout])

  const login = async (username: string, password: string, beforeEnter?: (me: Me) => void) => {
    const r = await post<{ token: string; user: Me; first_in_year: boolean; school_year_name?: string }>('/auth/login', { username, password })
    qc.clear()
    setToken(r.token)
    setFirst(r.first_in_year)
    setSchoolYearName(r.school_year_name ?? null)
    beforeEnter?.(r.user)
    setMe(r.user)
  }

  const has = (...roles: string[]) => hasRole(me, ...roles)

  return <AuthCtx.Provider value={{ me, loading, loadError, firstInYear, schoolYearName, login, logout, refresh, replaceMe: setMe, has }}>{children}</AuthCtx.Provider>
}

export const useAuth = () => useContext(AuthCtx)
