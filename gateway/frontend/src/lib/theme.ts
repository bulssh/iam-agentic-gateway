import { useLayoutEffect, useState, useSyncExternalStore } from 'react'

type Theme = 'light' | 'dark'

const systemTheme = window.matchMedia('(prefers-color-scheme: dark)')

function subscribeToSystemTheme(onChange: () => void) {
  systemTheme.addEventListener('change', onChange)
  return () => systemTheme.removeEventListener('change', onChange)
}

function getSystemTheme(): Theme {
  return systemTheme.matches ? 'dark' : 'light'
}

function getSavedTheme(): Theme | null {
  const savedTheme = localStorage.getItem('theme')
  return savedTheme === 'light' || savedTheme === 'dark' ? savedTheme : null
}

export function useTheme() {
  const [preference, setPreference] = useState(getSavedTheme)
  const systemPreference = useSyncExternalStore(subscribeToSystemTheme, getSystemTheme)
  const theme = preference ?? systemPreference

  useLayoutEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark')
  }, [theme])

  function toggleTheme() {
    const nextTheme = theme === 'dark' ? 'light' : 'dark'
    localStorage.setItem('theme', nextTheme)
    setPreference(nextTheme)
  }

  return { isDark: theme === 'dark', toggleTheme }
}
