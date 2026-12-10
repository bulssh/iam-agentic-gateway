/**
 * Layout.tsx - Mise en page principale avec sidebar et header.
 *
 * Structure :
 *   - Sidebar gauche (fixe sur desktop, overlay sur mobile) avec navigation
 *   - Header avec : selecteur de langue,
 *     bouton Arret d'urgence (appelle emergencyStop API), bouton Logout
 *   - Zone de contenu principal (children)
 *
 * Navigation : les items sont definis par des cles i18n (traduction FR/EN/ES)
 * Le bouton Arret d'urgence dans le header demande confirmation avant d'appeler
 * l'API POST /api/v1/admin/emergency-stop qui desactive tout le provisionnement.
 */
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useAuthStore } from '../store/auth'
import { emergencyStop, logoutSession } from '../lib/api'
import LanguageSelector from './LanguageSelector'
import Modal from './Modal'
import {
  LayoutDashboard,
  FileCode2,
  GitPullRequest,
  RefreshCw,
  FileText,
  Settings,
  LogOut,
  Menu,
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

export default function Layout({ children }: LayoutProps) {
  const { t } = useTranslation()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()
  const mainRef = useRef<HTMLElement>(null)
  const previousPath = useRef(location.pathname)

  useEffect(() => {
    if (previousPath.current !== location.pathname) mainRef.current?.focus()
    previousPath.current = location.pathname
  }, [location.pathname])

  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 1024px)')
    const closeOnDesktop = (event: MediaQueryListEvent) => {
      if (event.matches) setSidebarOpen(false)
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [])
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
    <div className="min-h-screen bg-gray-50">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[60] btn-primary">
        {t('accessibility.skip')}
      </a>

      {sidebarOpen && (
        <Modal id="mobile-navigation" titleId="mobile-navigation-title" closeOnBackdrop
          onClose={() => setSidebarOpen(false)}
          className="fixed inset-y-0 left-0 right-auto m-0 h-dvh max-h-none w-64 max-w-full p-0 overflow-y-auto shadow-xl">
          <div className="flex items-center justify-between h-16 px-6 border-b">
            <span id="mobile-navigation-title" tabIndex={-1} data-dialog-title className="text-xl font-bold text-blue-700">{t('accessibility.navigation')}</span>
            <button type="button" aria-label={t('accessibility.closeMenu')} onClick={() => setSidebarOpen(false)}>
              <X aria-hidden="true" className="w-6 h-6" />
            </button>
          </div>
          <nav aria-label={t('accessibility.navigation')} className="p-4 space-y-1">
            {navigation.map((item) => {
              const isActive = location.pathname === item.href
              return (
                <Link
                  key={item.key}
                  to={item.href}
                  aria-current={isActive ? 'page' : undefined}
                  className={`flex items-center px-4 py-3 rounded-lg transition-colors ${
                    isActive
                      ? 'bg-blue-50 text-blue-600'
                      : 'text-gray-700 hover:bg-gray-100'
                  }`}
                  onClick={() => setSidebarOpen(false)}
                >
                  <item.icon aria-hidden="true" className="w-5 h-5 mr-3" />
                  {t(item.key)}
                </Link>
              )
            })}
          </nav>
        </Modal>
      )}

      {/* Desktop sidebar */}
      <div className="hidden lg:fixed lg:inset-y-0 lg:flex lg:w-64 lg:flex-col">
        <div className="flex flex-col flex-1 bg-white border-r border-gray-200">
          <div className="flex items-center h-16 px-6 border-b">
            <span className="text-xl font-bold text-blue-600">Gateway IAM</span>
          </div>
          <nav aria-label={t('accessibility.navigation')} className="flex-1 p-4 space-y-1 overflow-y-auto">
            {navigation.map((item) => {
              const isActive = location.pathname === item.href
              return (
                <Link
                  key={item.key}
                  to={item.href}
                  aria-current={isActive ? 'page' : undefined}
                  className={`flex items-center px-4 py-3 rounded-lg transition-colors ${
                    isActive
                      ? 'bg-blue-50 text-blue-600'
                      : 'text-gray-700 hover:bg-gray-100'
                  }`}
                >
                  <item.icon aria-hidden="true" className="w-5 h-5 mr-3" />
                  {t(item.key)}
                </Link>
              )
            })}
          </nav>
          <div className="p-4 border-t">
            <div className="flex items-center mb-4">
              <div className="w-10 h-10 bg-blue-100 rounded-full flex items-center justify-center">
                <span className="text-blue-600 font-semibold">
                  {user?.username?.[0]?.toUpperCase() || 'U'}
                </span>
              </div>
              <div className="ml-3">
                <p className="font-medium">{user?.username}</p>
                <p className="text-sm text-gray-600">
                  {user?.roles?.join(', ')}
                </p>
              </div>
            </div>
            <button
              onClick={handleLogout}
              className="flex items-center w-full px-4 py-2 text-gray-700 rounded-lg hover:bg-gray-100"
            >
              <LogOut aria-hidden="true" className="w-5 h-5 mr-3" />
              {t('common.logout')}
            </button>
          </div>
        </div>
      </div>

      {/* Main content */}
      <div className="lg:pl-64">
        {/* Top bar */}
        <header className="sticky top-0 z-40 flex items-center h-16 px-4 bg-white border-b border-gray-200 lg:px-8">
          <button
            type="button"
            className="lg:hidden"
            aria-label={t('accessibility.openMenu')}
            aria-expanded={sidebarOpen}
            aria-controls={sidebarOpen ? 'mobile-navigation' : undefined}
            onClick={() => setSidebarOpen(true)}
          >
            <Menu aria-hidden="true" className="w-6 h-6" />
          </button>

          <div className="flex-1" />

          {/* Language selector */}
          <LanguageSelector />

          {/* Emergency stop button */}
          {can('system:control') && (
          <button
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
            className="flex items-center px-4 py-2 ml-2 text-red-700 bg-red-50 rounded-lg hover:bg-red-100 transition-colors"
          >
            <AlertTriangle aria-hidden="true" className="w-5 h-5 mr-2" />
            {t('nav.emergencyStop')}
          </button>
          )}

          {/* Logout button */}
          <button
            onClick={handleLogout}
            className="flex items-center ml-2 px-4 py-2 text-gray-600 bg-gray-100 rounded-lg hover:bg-gray-200 transition-colors"
          >
            <LogOut aria-hidden="true" className="w-5 h-5 mr-2" />
            {t('common.logout')}
          </button>
        </header>

        {/* Page content */}
        <main id="main-content" ref={mainRef} tabIndex={-1} className="p-4 lg:p-8">{children}</main>
      </div>
    </div>
  )
}
