/**
 * main.tsx - Point d'entree de l'application React.
 *
 * Configure les providers globaux :
 *   - React.StrictMode : detection des problemes en dev
 *   - QueryClientProvider : TanStack React Query (staleTime 30 s, retry 1), vide a chaque
 *     changement de compte pour ne jamais montrer les donnees de la personne precedente
 *   - BrowserRouter : routing cote client (react-router-dom)
 *   - i18n : initialise automatiquement via import './i18n'
 */
import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { useAuthStore } from './store/auth'
import './index.css'
import './i18n'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30 * 1000,
      retry: 1,
    },
  },
})

// Changement de compte (deconnexion, autre personne) : le cache appartenait a la session precedente.
let currentUser = useAuthStore.getState().user?.username ?? null
useAuthStore.subscribe((state) => {
  const next = state.user?.username ?? null
  if (next !== currentUser) {
    currentUser = next
    queryClient.clear()
  }
})

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
)
