import type { Metadata } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: 'TaskTraceAI - Agent Dashboard',
  description: 'Local-first AI operator for desktop and browser workflows with auditable traces.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-surface-950 antialiased">
        {children}
      </body>
    </html>
  )
}
