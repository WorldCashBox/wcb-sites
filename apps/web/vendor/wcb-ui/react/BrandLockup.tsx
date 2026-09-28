'use client'

import type { ComponentType, ReactNode } from 'react'

type BrandLinkProps = {
  href: string
  className?: string
  'aria-label'?: string
  children?: ReactNode
}

type Props = {
  href?: string | null
  subtitle?: string
  className?: string
  markSrc?: string
  ariaLabel?: string
  /** Soft-nav wrapper (e.g. next/link). Falls back to native <a>. */
  linkComponent?: ComponentType<BrandLinkProps>
}

export function BrandLockup({
  href = '/',
  subtitle,
  className = '',
  markSrc = '/brand/logo-icon.png',
  ariaLabel = 'WorldCashbox',
  linkComponent: LinkComponent,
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

  const cls = `brand-lockup ${className}`.trim()

  if (href) {
    if (LinkComponent) {
      return (
        <LinkComponent href={href} className={cls} aria-label={ariaLabel}>
          {inner}
        </LinkComponent>
      )
    }
    return (
      <a href={href} className={cls} aria-label={ariaLabel}>
        {inner}
      </a>
    )
  }

  return <div className={cls}>{inner}</div>
}
