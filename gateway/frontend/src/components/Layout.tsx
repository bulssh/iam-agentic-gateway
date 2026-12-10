/**
 * Layout.tsx - Mise en page principale avec sidebar et header.
 *
 * Structure :
 *   - Sidebar gauche (fixe sur desktop, overlay sur mobile) avec navigation
 *   - Header avec : selecteur de langue, bouton de theme,
 *     bouton Arret d'urgence (appelle emergencyStop API), bouton Logout
 *   - Zone de contenu principal (children)
 *
 * Navigation : les items sont definis par des cles i18n (traduction FR/EN)
 * Le bouton Arret d'urgence dans le header demande confirmation avant d'appeler
 * l'API POST /api/v1/admin/emergency-stop qui desactive tout le provisionnement.
 */
import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useAuthStore } from '../store/auth'
import { emergencyStop, logoutSession } from '../lib/api'
import LanguageSelector from './LanguageSelector'
import {
  LayoutDashboard,
  FileCode2,
  GitPullRequest,
  RefreshCw,
  FileText,
  Settings,
  LogOut,
  Menu,
  Moon,
  Sun,
  X,
  AlertTriangle,
  Database,
  Users,
  UserCog,
  Bot,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'

interface LayoutProps {
  children: React.ReactNode
  isDark: boolean
  onToggleTheme: () => void
}

// Items de navigation avec cles i18n pour la traduction multi-langue
const navigationKeys = [
  { key: 'nav.dashboard', href: '/dashboard', icon: LayoutDashboard, permission: 'system:read' },
  { key: 'nav.users', href: '/dashboard/identities', icon: Users, permission: 'identities:read' },
  { key: 'nav.rules', href: '/dashboard/rules', icon: FileCode2, permission: 'config:read' },
  { key: 'nav.workflows', href: '/dashboard/workflows', icon: GitPullRequest, permission: 'workflow:read' },
  { key: 'nav.reconciliation', href: '/dashboard/reconciliation', icon: RefreshCw, permission: 'reconcile:read' },
  { key: 'nav.copilot', href: '/dashboard/copilot', icon: Sparkles, permission: 'workflow:open' },
  { key: 'nav.monitoring', href: '/dashboard/monitoring', icon: ShieldAlert, permission: 'reconcile:read' },
  { key: 'nav.connectors', href: '/dashboard/connectors', icon: Database, permission: 'config:read' },
  { key: 'nav.gatewayUsers', href: '/dashboard/gateway-users', icon: UserCog, permission: 'users:manage' },
  { key: 'nav.audit', href: '/dashboard/audit', icon: FileText, permission: 'audit:read' },
  { key: 'nav.aiSettings', href: '/dashboard/ai-settings', icon: Bot, permission: 'config:read' },
  { key: 'nav.settings', href: '/dashboard/settings', icon: Settings, permission: 'config:read' },
]

export default function Layout({ children, isDark, onToggleTheme }: LayoutProps) {
  const { t } = useTranslation()
  const themeAction = t(isDark ? 'theme.switchToLight' : 'theme.switchToDark')
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()
  const { user, logout, can } = useAuthStore()
  const navigation = navigationKeys.filter((item) => can(item.permission))

  const handleLogout = async () => {
    try {
      await logoutSession() // revoque le jeton cote serveur
    } catch {
      // session deja expiree : rien a revoquer
    }
    logout()
    navigate('/login')
  }

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-950">
      {/* Mobile sidebar */}
      <div
        className={`fixed inset-0 z-50 lg:hidden ${
          sidebarOpen ? 'block' : 'hidden'
        }`}
      >
        <div
          className="fixed inset-0 bg-gray-900/50"
          onClick={() => setSidebarOpen(false)}
        />
        <div className="fixed inset-y-0 left-0 w-64 bg-white dark:bg-gray-900 shadow-xl">
          <div className="flex items-center justify-between h-16 px-6 border-b">
            <span className="text-xl font-bold text-blue-600 dark:text-blue-400">Gateway IAM</span>
            <button onClick={() => setSidebarOpen(false)}>
              <X className="w-6 h-6" />
            </button>
          </div>
          <nav className="p-4 space-y-1">
            {navigation.map((item) => {
              const isActive = location.pathname === item.href
              return (
                <Link
                  key={item.key}
                  to={item.href}
                  className={`flex items-center px-4 py-3 rounded-lg transition-colors ${
                    isActive
                      ? 'bg-blue-50 dark:bg-blue-900/40 text-blue-600 dark:text-blue-400'
                      : 'text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700'
                  }`}
                  onClick={() => setSidebarOpen(false)}
                >
                  <item.icon className="w-5 h-5 mr-3" />
                  {t(item.key)}
                </Link>
              )
            })}
          </nav>
        </div>
      </div>

      {/* Desktop sidebar */}
      <div className="hidden lg:fixed lg:inset-y-0 lg:flex lg:w-64 lg:flex-col">
        <div className="flex flex-col flex-1 bg-white dark:bg-gray-900 border-r border-gray-200 dark:border-gray-700">
          <div className="flex items-center h-16 px-6 border-b">
            <span className="text-xl font-bold text-blue-600 dark:text-blue-400">Gateway IAM</span>
          </div>
          <nav className="flex-1 p-4 space-y-1 overflow-y-auto">
            {navigation.map((item) => {
              const isActive = location.pathname === item.href
              return (
                <Link
                  key={item.key}
                  to={item.href}
                  className={`flex items-center px-4 py-3 rounded-lg transition-colors ${
                    isActive
                      ? 'bg-blue-50 dark:bg-blue-900/40 text-blue-600 dark:text-blue-400'
                      : 'text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-700'
                  }`}
                >
                  <item.icon className="w-5 h-5 mr-3" />
                  {t(item.key)}
                </Link>
              )
            })}
          </nav>
          <div className="p-4 border-t">
            <div className="flex items-center mb-4">
              <div className="w-10 h-10 bg-blue-100 dark:bg-blue-900/40 rounded-full flex items-center justify-center">
                <span className="text-blue-600 dark:text-blue-400 font-semibold">
                  {user?.username?.[0]?.toUpperCase() || 'U'}
                </span>
              </div>
              <div className="ml-3">
                <p className="font-medium">{user?.username}</p>
                <p className="text-sm text-gray-500 dark:text-gray-400">
                  {user?.roles?.join(', ')}
                </p>
              </div>
            </div>
            <button
              onClick={handleLogout}
              className="flex items-center w-full px-4 py-2 text-gray-700 dark:text-gray-200 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-700"
            >
              <LogOut className="w-5 h-5 mr-3" />
              {t('common.logout')}
            </button>
          </div>
        </div>
      </div>

      {/* Main content */}
      <div className="lg:pl-64">
        {/* Top bar */}
        <header className="sticky top-0 z-40 flex items-center h-16 px-4 bg-white dark:bg-gray-900 border-b border-gray-200 dark:border-gray-700 lg:px-8">
          <button
            className="lg:hidden"
            onClick={() => setSidebarOpen(true)}
          >
            <Menu className="w-6 h-6" />
          </button>

          <div className="flex-1" />

          {/* Language selector */}
          <LanguageSelector />
          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={themeAction}
            title={themeAction}
            className="ml-2 flex items-center justify-center rounded-lg bg-gray-100 dark:bg-gray-800 p-2 text-gray-600 dark:text-gray-300 hover:bg-gray-200 dark:hover:bg-gray-700"
          >
            {isDark ? <Sun className="h-5 w-5" aria-hidden="true" /> : <Moon className="h-5 w-5" aria-hidden="true" />}
          </button>

          {/* Emergency stop button */}
          {can('system:control') && (
          <button
            aria-label={t('nav.emergencyStop')}
            title={t('nav.emergencyStop')}
            onClick={async () => {
              if (confirm('ARRET D\'URGENCE : Voulez-vous vraiment arreter tout le provisionnement ?')) {
                try {
                  await emergencyStop()
                  alert('Systeme arrete. Allez dans Parametres pour reprendre.')
                } catch (err) {
                  alert('Erreur lors de l\'arret d\'urgence')
                }
              }
            }}
            className="flex items-center px-4 py-2 ml-2 text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-900/40 rounded-lg hover:bg-red-100 dark:hover:bg-red-800/50 transition-colors"
          >
            <AlertTriangle className="w-5 h-5 sm:mr-2" />
            <span className="hidden sm:inline">{t('nav.emergencyStop')}</span>
          </button>
          )}

          {/* Logout button */}
          <button
            aria-label={t('common.logout')}
            title={t('common.logout')}
            onClick={handleLogout}
            className="flex items-center ml-2 px-4 py-2 text-gray-600 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-700 transition-colors"
          >
            <LogOut className="w-5 h-5 sm:mr-2" />
            <span className="hidden sm:inline">{t('common.logout')}</span>
          </button>
        </header>

        {/* Page content */}
        <main className="p-4 lg:p-8">{children}</main>
      </div>
    </div>
  )
}
