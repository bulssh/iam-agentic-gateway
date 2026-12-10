import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { useAuthStore, type User } from '../store/auth'

export function renderPage(page: ReactElement, user?: Partial<User>) {
  if (user) {
    useAuthStore.getState().login('jeton-test', {
      username: 'admin-test',
      roles: ['admin'],
      permissions: [],
      must_change_password: false,
      ...user,
    })
  }
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false, gcTime: 0 } },
  })
  return {
    utilisateur: userEvent.setup(),
    ...render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>{page}</MemoryRouter>
      </QueryClientProvider>,
    ),
  }
}
