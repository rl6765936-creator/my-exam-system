/** ת"ז במסכים: מוסתרת חלקית, רק ארבע הספרות האחרונות (*****1234). אפיון טכנולוגי §3.3, משימה 107.
 * הערך המלא נשאר בשרת ובטופס העריכה של המזכירות, והחיפוש לפי ת"ז ממשיך לעבוד. */
export function maskNationalId(id: string | null | undefined): string {
  if (!id) return ''
  const digits = String(id).padStart(9, '0')
  return '*****' + digits.slice(-4)
}

const NATIONAL_ID_HEADERS = new Set(['ת"ז', 'ת״ז', 'תעודת זהות', 'national_id'])

/** תא משורת אקסל גולמית (תצוגה מקדימה, תור הטיפול): עמודת ת"ז מוסתרת, שאר העמודות כמו שהן. */
export function maskRawCell(header: string, value: unknown): string {
  if (value === null || value === undefined) return ''
  return NATIONAL_ID_HEADERS.has(header.trim()) ? maskNationalId(String(value)) : String(value)
}
