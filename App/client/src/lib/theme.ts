import { useSyncExternalStore } from 'react'

/**
 * Light / dark theme. The palette is CSS variables in public/brand/ironshore-theme.css: light on :root,
 * dark on html.dark. index.html applies the stored choice before the first paint, so there is no flash.
 * The choice is a display preference only (no data); without one the OS setting decides.
 */
export type Theme = 'light' | 'dark'

const KEY = 'ironshore_theme'
const media = () => window.matchMedia('(prefers-color-scheme: dark)')
const listeners = new Set<() => void>()

function stored(): Theme | null {
  try {
    const value = localStorage.getItem(KEY)
    return value === 'light' || value === 'dark' ? value : null
  } catch {
    return null
  }
}

export const currentTheme = (): Theme => (document.documentElement.classList.contains('dark') ? 'dark' : 'light')

function apply(theme: Theme) {
  const root = document.documentElement
  root.classList.toggle('dark', theme === 'dark')
  root.classList.toggle('light', theme === 'light')
  listeners.forEach((l) => l())
}

export function setTheme(theme: Theme) {
  try {
    localStorage.setItem(KEY, theme)
  } catch { /* storage unavailable: the choice lasts for this page */ }
  apply(theme)
}

/** Follow the OS setting until the user picks a theme. */
export function watchSystemTheme() {
  media().addEventListener('change', (e) => {
    if (!stored()) apply(e.matches ? 'dark' : 'light')
  })
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export const useTheme = (): Theme => useSyncExternalStore(subscribe, currentTheme, () => 'light')

/** A theme token as a CSS value. SVG attributes resolve var() at paint time, so charts follow the theme. */
export const token = (name: string) => `var(--is-${name})`

/** Chart colours, as tokens, so Recharts fills and strokes switch with the theme. */
export const chart = {
  grid: token('rule'),
  axis: token('muted'),
  ink: token('ink'),
  surface: token('surface-1'),
  primary: token('primary'),
  green: token('green-solid'),
  amber: token('amber-solid'),
  red: token('red'),
  orange: token('orange'),
  purple: token('purple'),
  magenta: token('magenta'),
  link: token('link'),
  series: [1, 2, 3, 4, 5, 6].map((i) => token(`series-${i}`)),
  tooltip: { backgroundColor: token('tooltip'), border: `1px solid ${token('rule-strong')}`, color: token('ink') },
} as const
