import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { Navigate } from 'react-router-dom'
import { api, getToken, post, setToken, setUnauthorizedHandler } from './api'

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
  postpone_reasons: string[]
}

type Ctx = {
  me: Me | null
  loading: boolean
  firstInYear: boolean
  login: (u: string, p: string) => Promise<void>
  logout: () => void
  refresh: () => Promise<void>
  has: (...roles: string[]) => boolean
}

const AuthCtx = createContext<Ctx>(null as unknown as Ctx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(!!getToken())
  const [firstInYear, setFirst] = useState(false)

  const logout = useCallback(() => {
    setToken(null)
    setMe(null)
  }, [])

  const refresh = useCallback(async () => {
    if (!getToken()) return
    try {
      setMe(await api<Me>('/me'))
    } catch {
      logout()
    } finally {
      setLoading(false)
    }
  }, [logout])

  useEffect(() => {
    setUnauthorizedHandler(logout)
    refresh()
  }, [refresh, logout])

  const login = async (username: string, password: string) => {
    const r = await post<{ token: string; user: Me; first_in_year: boolean }>('/auth/login', { username, password })
    setToken(r.token)
    setFirst(r.first_in_year)
    setMe(r.user)
  }

  const has = (...roles: string[]) => {
    if (!me) return false
    const rs = new Set(me.roles)
    if (rs.has('super_secretary')) rs.add('secretary')
    return roles.some((r) => rs.has(r))
  }

  return <AuthCtx.Provider value={{ me, loading, firstInYear, login, logout, refresh, has }}>{children}</AuthCtx.Provider>
}

export const useAuth = () => useContext(AuthCtx)

/** תפקידי הצוות (כמו STAFF בשרת). */
export const STAFF = ['coordinator', 'secretary', 'management'] as const

/**
 * מסתיר מסך או תפריט ממי שאין לה את התפקיד. ההרשאה האמיתית נבדקת בשרת (security.py);
 * כאן רק לא מציגים את מה שהשרת ממילא יחסום. מסך שלם: בלי fallback מפנים למסך הבית.
 */
export function RequireRole({ roles, children, fallback }: { roles: readonly string[]; children: ReactNode; fallback?: ReactNode }) {
  const { has } = useAuth()
  if (has(...roles)) return <>{children}</>
  return <>{fallback === undefined ? <Navigate to="/" replace /> : fallback}</>
}
