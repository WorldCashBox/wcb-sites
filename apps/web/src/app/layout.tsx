import type { Metadata } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: 'WCB Sites',
  description: 'Sites CMS Slice 01 foundation',
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="ru">
      <body>{children}</body>
    </html>
  )
}
