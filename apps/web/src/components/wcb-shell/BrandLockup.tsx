'use client'

import type { ReactNode } from 'react'

type Props = {
  href?: string | null
  subtitle?: string
  className?: string
  markSrc?: string
  ariaLabel?: string
}

export function BrandLockup({
  href = '/',
  subtitle,
  className = '',
  markSrc = '/brand/logo-icon.png',
  ariaLabel = 'WorldCashbox',
}: Props) {
  const inner: ReactNode = (
    <>
      <img
        className="brand-lockup__mark"
        src={markSrc}
        alt=""
        width={32}
        height={32}
        decoding="async"
      />
      <span className="brand-lockup__copy">
        <span className="brand-lockup__text">
          <span className="brand-lockup__world">World</span>
          <span className="brand-lockup__cashbox">Cashbox</span>
        </span>
        {subtitle ? (
          <span className="brand-lockup__subtitle">{subtitle}</span>
        ) : null}
      </span>
    </>
  )

  if (href) {
    return (
      <a
        href={href}
        className={`brand-lockup ${className}`.trim()}
        aria-label={ariaLabel}
      >
        {inner}
      </a>
    )
  }

  return <div className={`brand-lockup ${className}`.trim()}>{inner}</div>
}
