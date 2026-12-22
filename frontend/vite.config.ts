/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
  // בבדיקות: לקרוא את styles.css כטקסט (student.test.tsx בודק רוחב מינימלי וגופן בסיס), ו-assistant.css (מיקום הכפתור הצף)
  test: { css: { include: [/styles\.css/, /print\.css/, /design-board-v5\.css/, /assistant\.css/] } },
})
