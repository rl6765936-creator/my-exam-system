/** ת"ז במסכים: מוסתרת חלקית, רק ארבע הספרות האחרונות (*****1234). אפיון טכנולוגי §3.3, משימה 107.
 * הערך המלא נשאר בשרת ובטופס העריכה של המזכירות, והחיפוש לפי ת"ז ממשיך לעבוד. */
export function maskNationalId(id: string | null | undefined): string {
  if (!id) return ''
  const digits = String(id).padStart(9, '0')
  return '*****' + digits.slice(-4)
}
