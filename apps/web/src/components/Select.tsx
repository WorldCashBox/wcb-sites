'use client'

import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react'
import { createPortal } from 'react-dom'

function cn(...parts: Array<string | false | null | undefined>) {
  return parts.filter(Boolean).join(' ')
}

export type SelectOption = {
  value: string
  label: string
  color?: string
  disabled?: boolean
}

type SelectProps = {
  value: string
  options: SelectOption[]
  onChange: (value: string) => void
  'aria-label'?: string
  placeholder?: string
  className?: string
  disabled?: boolean
  /** Fire onChange then keep showing placeholder (add-menus). */
  clearAfterSelect?: boolean
}

type MenuPos = { top: number; left: number; width: number; maxHeight: number }

/** Custom listbox select — same pattern as Office (`ui-select`). */
export function Select({
  value,
  options,
  onChange,
  'aria-label': ariaLabel,
  placeholder = 'Выбрать…',
  className,
  disabled = false,
  clearAfterSelect = false,
}: SelectProps) {
  const listId = useId()
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLUListElement>(null)
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<MenuPos | null>(null)
  const [active, setActive] = useState(0)
  const [mounted, setMounted] = useState(false)

  useEffect(() => setMounted(true), [])

  const selected = useMemo(
    () => options.find((o) => o.value === value && o.value !== ''),
    [options, value],
  )

  const enabled = useMemo(() => options.filter((o) => !o.disabled), [options])

  const updatePos = useCallback(() => {
    const el = triggerRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const gap = 4
    const spaceBelow = window.innerHeight - r.bottom - gap - 8
    const spaceAbove = r.top - gap - 8
    const preferBelow = spaceBelow >= 160 || spaceBelow >= spaceAbove
    const maxHeight = Math.min(280, preferBelow ? spaceBelow : spaceAbove)
    const height = Math.max(120, maxHeight)
    const top = preferBelow ? r.bottom + gap : Math.max(8, r.top - gap - height)
    setPos({
      top,
      left: Math.min(r.left, window.innerWidth - Math.max(r.width, 11 * 16) - 8),
      width: Math.max(r.width, 11 * 16),
      maxHeight: height,
    })
  }, [])

  useLayoutEffect(() => {
    if (!open) return
    updatePos()
    const onScroll = () => updatePos()
    window.addEventListener('resize', updatePos)
    window.addEventListener('scroll', onScroll, true)
    return () => {
      window.removeEventListener('resize', updatePos)
      window.removeEventListener('scroll', onScroll, true)
    }
  }, [open, updatePos])

  useEffect(() => {
    if (!open) return
    const idx = Math.max(
      0,
      enabled.findIndex((o) => o.value === value),
    )
    setActive(idx === -1 ? 0 : idx)
  }, [open, enabled, value])

  useEffect(() => {
    if (!open) return
    function onDoc(e: MouseEvent) {
      const t = e.target as Node
      if (rootRef.current?.contains(t) || menuRef.current?.contains(t)) return
      setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  function commit(next: string) {
    onChange(next)
    setOpen(false)
    triggerRef.current?.focus()
  }

  function onTriggerKey(e: KeyboardEvent<HTMLButtonElement>) {
    if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      setOpen(true)
    }
  }

  function onMenuKey(e: KeyboardEvent<HTMLUListElement>) {
    if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      setOpen(false)
      triggerRef.current?.focus()
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((i) => Math.min(enabled.length - 1, i + 1))
      return
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => Math.max(0, i - 1))
      return
    }
    if (e.key === 'Home') {
      e.preventDefault()
      setActive(0)
      return
    }
    if (e.key === 'End') {
      e.preventDefault()
      setActive(Math.max(0, enabled.length - 1))
      return
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      const opt = enabled[active]
      if (opt) commit(opt.value)
    }
  }

  useEffect(() => {
    if (!open) return
    const el = menuRef.current?.querySelector<HTMLElement>(`[data-idx="${active}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [active, open])

  useEffect(() => {
    if (open) menuRef.current?.focus()
  }, [open])

  const label =
    clearAfterSelect || !selected ? placeholder : selected.label

  return (
    <div ref={rootRef} className={cn('ui-select', className)}>
      <button
        ref={triggerRef}
        type="button"
        className={cn('ui-select__trigger', open && 'is-open')}
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={onTriggerKey}
      >
        <span
          className={cn(
            'ui-select__value',
            !selected || clearAfterSelect ? 'is-placeholder' : undefined,
          )}
        >
          {selected?.color && !clearAfterSelect ? (
            <span
              className="ui-select__swatch"
              style={{ background: selected.color }}
              aria-hidden
            />
          ) : null}
          {label}
        </span>
        <span className="ui-select__chevron" aria-hidden>
          <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
            <path
              d="M4 6l4 4 4-4"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </span>
      </button>

      {mounted && open && pos
        ? createPortal(
            <ul
              ref={menuRef}
              id={listId}
              className="ui-select__menu"
              role="listbox"
              tabIndex={-1}
              aria-label={ariaLabel}
              style={{
                top: pos.top,
                left: pos.left,
                width: pos.width,
                maxHeight: pos.maxHeight,
              }}
              onKeyDown={onMenuKey}
            >
              {enabled.map((opt, i) => {
                const isSelected = !clearAfterSelect && opt.value === value
                return (
                  <li
                    key={opt.value === '' ? `__empty-${i}` : opt.value}
                    role="option"
                    data-idx={i}
                    aria-selected={isSelected}
                    className={cn(
                      'ui-select__option',
                      i === active && 'is-active',
                      isSelected && 'is-selected',
                    )}
                    onMouseEnter={() => setActive(i)}
                    onClick={() => commit(opt.value)}
                  >
                    {opt.color ? (
                      <span
                        className="ui-select__swatch"
                        style={{ background: opt.color }}
                        aria-hidden
                      />
                    ) : null}
                    <span className="ui-select__option-label">{opt.label}</span>
                  </li>
                )
              })}
            </ul>,
            document.body,
          )
        : null}
    </div>
  )
}
