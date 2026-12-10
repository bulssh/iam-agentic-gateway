import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'
import i18n from '../i18n'
import { useAuthStore } from '../store/auth'

beforeEach(async () => {
  await i18n.changeLanguage('fr')
})

afterEach(() => {
  vi.unstubAllGlobals()
  cleanup()
  useAuthStore.getState().logout()
  window.localStorage.clear()
  vi.resetAllMocks()
})
