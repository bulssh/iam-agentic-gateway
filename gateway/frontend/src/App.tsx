/**
 * App.tsx - Point d'entree du routage de l'application Gateway IAM.
 *
 * Structure des routes :
 *   / -> redirection vers /login
 *   /login -> Login (formulaire d'authentification)
 *   /change-password -> ChangePassword (mot de passe provisoire a remplacer)
 *   /dashboard/* -> Routes protegees (necessitent authentification)
 *     /dashboard -> Dashboard (vue d'ensemble connecteurs + services)
 *     /dashboard/rules -> Rules (regles de mapping Jinja2)
 *     /dashboard/workflows -> Workflows (approbation multi-niveaux)
 *     /dashboard/reconciliation -> Reconciliation (comparaison source/cible)
 *     /dashboard/connectors -> Connectors (CRUD connecteurs dynamiques)
 *     /dashboard/midpoint-users -> MidpointUsers (CRUD utilisateurs MidPoint)
 *     /dashboard/gateway-users -> Users (CRUD utilisateurs gateway + chaine approbation)
 *     /dashboard/audit -> AuditLogs (logs + recherche semantique)
 *     /dashboard/settings -> Settings (etat systeme, arret urgence, connecteurs)
 */
import { Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore } from './store/auth'
import { useTheme } from './lib/theme'
import Layout from './components/Layout'
import Login from './pages/Login'
import ChangePassword from './pages/ChangePassword'
import Dashboard from './pages/Dashboard'
import Rules from './pages/Rules'
import Workflows from './pages/Workflows'
import Reconciliation from './pages/Reconciliation'
import AiSettings from './pages/AiSettings'
import Monitoring from './pages/Monitoring'
import Copilot from './pages/Copilot'
import Settings from './pages/Settings'
import AuditLogs from './pages/AuditLogs'
import Connectors from './pages/Connectors'
import MidpointUsers from './pages/MidpointUsers'
import Users from './pages/Users'
import Identities from './pages/Identities'

/**
 * Garde de route privee - redirige vers /login si l'utilisateur n'est pas authentifie.
 * Utilise le store Zustand (useAuthStore) pour verifier l'etat d'authentification.
 */
function PrivateRoute({ children }: { children: React.ReactNode }) {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated)
  const mustChange = useAuthStore((state) => state.user?.must_change_password)
  if (!isAuthenticated) return <Navigate to="/login" />
  if (mustChange) return <Navigate to="/change-password" />
  return <>{children}</>
}

/** Route reservee aux comptes qui ont la permission indiquee. */
function RequirePermission({ permission, children }: { permission: string; children: React.ReactNode }) {
  const allowed = useAuthStore((state) => state.can(permission))
  return allowed ? <>{children}</> : <Navigate to="/dashboard" replace />
}

function App() {
  const { isDark, toggleTheme } = useTheme()

  return (
    <Routes>
      <Route path="/" element={<Navigate to="/login" replace />} />
      <Route path="/login" element={<Login />} />
      <Route path="/change-password" element={<ChangePassword />} />
      <Route
        path="/dashboard/*"
        element={
          <PrivateRoute>
            <Layout isDark={isDark} onToggleTheme={toggleTheme}>
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/operations" element={<Navigate to="/dashboard/workflows" replace />} />
                <Route path="/rules" element={<RequirePermission permission="config:read"><Rules /></RequirePermission>} />
                <Route path="/workflows" element={<RequirePermission permission="workflow:read"><Workflows /></RequirePermission>} />
                <Route path="/reconciliation" element={<RequirePermission permission="reconcile:read"><Reconciliation /></RequirePermission>} />
                <Route path="/connectors" element={<RequirePermission permission="config:read"><Connectors /></RequirePermission>} />
                <Route path="/identities" element={<RequirePermission permission="identities:read"><Identities /></RequirePermission>} />
                <Route path="/midpoint-users" element={<RequirePermission permission="identities:read"><MidpointUsers /></RequirePermission>} />

                <Route path="/gateway-users" element={<RequirePermission permission="users:manage"><Users /></RequirePermission>} />
                <Route path="/audit" element={<RequirePermission permission="audit:read"><AuditLogs /></RequirePermission>} />
                <Route path="/copilot" element={<RequirePermission permission="workflow:open"><Copilot /></RequirePermission>} />
                <Route path="/monitoring" element={<RequirePermission permission="reconcile:read"><Monitoring /></RequirePermission>} />
                <Route path="/ai-settings" element={<RequirePermission permission="config:read"><AiSettings /></RequirePermission>} />
                <Route path="/settings" element={<RequirePermission permission="config:read"><Settings /></RequirePermission>} />
              </Routes>
            </Layout>
          </PrivateRoute>
        }
      />
    </Routes>
  )
}

export default App
