// כלי עזר לבדיקות נגישות (S3 #169, משימה 103): מריץ axe-core על רכיב שנרנדר ומחזיר את ההפרות בצורה קריאה.
// ניגודיות צבעים לא נבדקת כאן (jsdom לא מחשב סגנונות); היא נבדקת מול ערכי ה-CSS ב-a11y.test.tsx.
import axe from 'axe-core'

export async function violations(root: Element = document.body): Promise<string[]> {
  const res = await axe.run(root, {
    runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'best-practice'] },
    rules: { 'color-contrast': { enabled: false }, region: { enabled: false } },
  })
  return res.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}
