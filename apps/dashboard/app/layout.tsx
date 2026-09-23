import type { Metadata } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: 'AMS — Agent Economics',
  description: 'Agent Economics Platform',
}

export default function RootLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-canvas-50 text-graphite-900 antialiased">
        {children}
      </body>
    </html>
  )
}
