type IconProps = { size?: number; className?: string }

function stroke(props: IconProps) {
  return {
    width: props.size ?? 17,
    height: props.size ?? 17,
    viewBox: '0 0 24 24',
    fill: 'none' as const,
    className: props.className,
    'aria-hidden': true as const,
  }
}

export function IconChat(props: IconProps = {}) {
  return (
    <svg {...stroke(props)} stroke="currentColor" strokeWidth="1.75" strokeLinejoin="round" strokeLinecap="round">
      <path d="M7 4h10a4 4 0 0 1 4 4v6a4 4 0 0 1-4 4h-6l-6 3v-3.5A4 4 0 0 1 3 14V8a4 4 0 0 1 4-4Z" />
      <path d="M8 9h8m-8 4h5" />
    </svg>
  )
}

export function IconSettings(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <circle cx="12" cy="12" r="3" stroke="currentColor" strokeWidth="1.75" />
      <path
        d="M19.4 15a1.7 1.7 0 0 0 .34 1.87l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06A1.7 1.7 0 0 0 15 19.4a1.7 1.7 0 0 0-1 .6 1.7 1.7 0 0 0-.4 1.1V21a2 2 0 1 1-4 0v-.09A1.7 1.7 0 0 0 9 19.4a1.7 1.7 0 0 0-1.87.34l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.7 1.7 0 0 0 4.6 15a1.7 1.7 0 0 0-.6-1 1.7 1.7 0 0 0-1.1-.4H3a2 2 0 1 1 0-4h.09A1.7 1.7 0 0 0 4.6 9a1.7 1.7 0 0 0-.34-1.87l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.7 1.7 0 0 0 9 4.6a1.7 1.7 0 0 0 1-.6 1.7 1.7 0 0 0 .4-1.1V3a2 2 0 1 1 4 0v.09A1.7 1.7 0 0 0 15 4.6a1.7 1.7 0 0 0 1.87-.34l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.7 1.7 0 0 0 19.4 9c.24.3.45.63.6 1 .13.33.2.7.2 1.07s-.07.74-.2 1.07c-.15.37-.36.7-.6 1Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function IconHome(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6H10v6H5a1 1 0 0 1-1-1v-9.5Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function IconPromo(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M4 8.5A2.5 2.5 0 0 1 6.5 6H14l6 6-7.5 7.5L6 13.5V8.5Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <circle cx="9" cy="10" r="1.25" fill="currentColor" />
    </svg>
  )
}

export function IconCatalog(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M4.5 7.5h15M4.5 12h15M4.5 16.5h10"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
    </svg>
  )
}

export function IconOverview(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <rect
        x="4"
        y="4"
        width="7"
        height="7"
        rx="1.2"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      <rect
        x="13"
        y="4"
        width="7"
        height="7"
        rx="1.2"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      <rect
        x="4"
        y="13"
        width="7"
        height="7"
        rx="1.2"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      <rect
        x="13"
        y="13"
        width="7"
        height="7"
        rx="1.2"
        stroke="currentColor"
        strokeWidth="1.75"
      />
    </svg>
  )
}

export function IconCategories(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M6 5.5h12M6 12h12M6 18.5h8"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
      <circle cx="4" cy="5.5" r="1" fill="currentColor" />
      <circle cx="4" cy="12" r="1" fill="currentColor" />
      <circle cx="4" cy="18.5" r="1" fill="currentColor" />
    </svg>
  )
}

export function IconMedia(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <rect
        x="3.5"
        y="5"
        width="17"
        height="14"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.75"
      />
      <circle cx="9" cy="11" r="1.75" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M3.5 16.5 9 13l3.5 2.5L15 13l5.5 3.5"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
    </svg>
  )
}

export function IconPublish(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M12 3v12M8 11l4 4 4-4"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M5 19h14"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
    </svg>
  )
}

export function IconArticles(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M6 4.5h9.5L18.5 7.5V19a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V5.5a1 1 0 0 1 1-1Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <path
        d="M15 4.5V8h3.5M8 11.5h8M8 15h6"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

/** @deprecated use IconPublish */
export function IconRelease(props: IconProps = {}) {
  return <IconPublish {...props} />
}

export function IconOffice(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M4 20V6.5A1.5 1.5 0 0 1 5.5 5h7A1.5 1.5 0 0 1 14 6.5V20M14 9h4.5A1.5 1.5 0 0 1 20 10.5V20"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
      />
      <path
        d="M7 9h3M7 12.5h3M7 16h3M16.5 13h1M16.5 16h1"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
    </svg>
  )
}

export function IconIntegrations(props: IconProps = {}) {
  return (
    <svg {...stroke(props)}>
      <path
        d="M9.5 14.5 14.5 9.5"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
      <path
        d="M11 7.5 13.2 5.3a3.1 3.1 0 0 1 4.4 4.4L15.5 12"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M13 16.5 10.8 18.7a3.1 3.1 0 0 1-4.4-4.4L8.5 12"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}
