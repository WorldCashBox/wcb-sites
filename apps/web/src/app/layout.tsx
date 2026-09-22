import type { Metadata } from 'next'
import { Onest } from 'next/font/google'
import './globals.css'

const onest = Onest({
  subsets: ['cyrillic', 'latin'],
  variable: '--font-onest',
})

export const metadata: Metadata = {
  title: 'Sites · WorldCashbox',
  description: 'CMS сайтов WorldCashbox',
  icons: { icon: '/brand/logo-icon.png' },
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="ru" className={onest.variable} suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('wcb_sites_theme');if(!t)t=window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';document.documentElement.setAttribute('data-theme',t);var m=localStorage.getItem('wcb_sites_sidebar_mode');if(m!=='pinned'&&m!=='hover'&&m!=='manual')m='pinned';document.documentElement.setAttribute('data-sidebar',m);}catch(e){}})();`,
          }}
        />
      </head>
      <body>{children}</body>
    </html>
  )
}
