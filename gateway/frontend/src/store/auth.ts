/**
 * auth.ts - Store d'authentification global (Zustand + persist).
 *
 * Garde le JWT et le compte connecte (roles, permissions de la matrice RBAC).
 * Les permissions viennent de GET /admin/me : la console masque ce que le
 * compte ne peut pas faire, l'API reste seule juge (403 sinon).
 */
import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export interface User {
  username: string
  roles: string[]
  permissions: string[]
  must_change_password: boolean
}

interface AuthState {
  token: string | null
  user: User | null
  isAuthenticated: boolean
  login: (token: string, user: User) => void
  setUser: (user: User) => void
  logout: () => void
  can: (permission: string) => boolean
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      user: null,
      isAuthenticated: false,
      login: (token, user) => set({ token, user, isAuthenticated: true }),
      setUser: (user) => set({ user }),
      logout: () => set({ token: null, user: null, isAuthenticated: false }),
      can: (permission) => get().user?.permissions?.includes(permission) ?? false,
    }),
    {
      name: 'auth-storage',
      partialize: (state) => ({
        token: state.token,
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
    }
  )
)
