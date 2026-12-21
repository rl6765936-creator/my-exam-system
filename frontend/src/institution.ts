import { useAuth } from './auth'
import { useApi } from './hooks'

/** שם הסמינר מהגדרות המערכת (U16, #457, החלטה 1670). ריק = לא הוגדר, ואז מציגים רק את שם המערכת.
 * מחוברת – מ-/me; לפני התחברות (מסך הכניסה) – מנקודת הקצה הציבורית /institution. */
export function useInstitutionName(): string {
  const { me } = useAuth()
  const pub = useApi<{ name: string }>(me ? null : '/institution')
  return ((me ? me.institution_name : pub.data?.name) ?? '').trim()
}
