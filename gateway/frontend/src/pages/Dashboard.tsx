/**
 * Dashboard.tsx - Tableau de bord principal de la Gateway IAM.
 *
 * Affiche :
 *   1. Etat du systeme (actif/arrete) en haut a droite
 *   2. Grille des connecteurs configures avec leur statut de sante :
 *      - Vert (healthy) = connecte | Rouge (unhealthy) = erreur | Jaune = inconnu
 *      - Couleur par type : bleu=LDAP, orange=ERP, violet=SQL, indigo=IGA/MidPoint
 *      - Bouton "Tester tout" lance un health check sur tous les connecteurs
 *      - Clic sur un connecteur navigue vers /dashboard/connectors
 *   3. Services MidPoint : statut en temps reel de DB, Redis, LDAP, MidPoint
 *   4. Activite (UI-01) : demandes a valider, demandes recentes, alertes de la
 *      surveillance de nuit et ecarts de reconciliation ouverts (selon les droits)
 *
 * Rafraichissement automatique :
 *   - Statut systeme : toutes les 30 secondes
 *   - Liste des connecteurs : toutes les 60 secondes
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import {
  getConnectors,
  getFindings,
  getMonitoringRuns,
  getPendingApprovals,
  getReconciliationSummary,
  getSystemStatus,
  listAccessRequests,
  runHealthChecks,
} from '../lib/api'
import { useAuthStore } from '../store/auth'
import {
  Activity as ActivityIcon,
  CheckCircle,
  XCircle,
  Clock,
  Server,
  Database,
  RefreshCw,
  Plug,
  Globe,
} from 'lucide-react'
import { useState } from 'react'

const REQUEST_TYPES: Record<string, string> = { get joiner() { return i18n.t('pages.dashboard.joiner') }, get mover() { return i18n.t('pages.dashboard.mover') }, get leaver() { return i18n.t('pages.dashboard.leaver') }, get access() { return i18n.t('pages.dashboard.access') } }
const REQUEST_STATUS: Record<string, string> = {
  get AWAITING_APPROVAL() { return i18n.t('pages.dashboard.awaiting') }, get APPROVED() { return i18n.t('pages.dashboard.approved') }, get IN_PROGRESS() { return i18n.t('pages.dashboard.inProgress') }, get SUCCESS() { return i18n.t('pages.dashboard.success') },
  get FAILED() { return i18n.t('pages.dashboard.failed') }, get ROLLED_BACK() { return i18n.t('pages.dashboard.rolledBack') }, get REJECTED() { return i18n.t('pages.dashboard.rejected') },
}

/** Activite (UI-01) : ce qui attend une decision, ce qui vient de se passer, ce qui alerte. */
function Activity() {
  const { t } = useTranslation()
  const can = useAuthStore((s) => s.can)
  const approvals = useQuery({ queryKey: ['pendingApprovals'], queryFn: getPendingApprovals, enabled: can('workflow:approve'), refetchInterval: 60000 })
  const requests = useQuery({ queryKey: ['accessRequests'], queryFn: () => listAccessRequests(), enabled: can('workflow:read'), refetchInterval: 60000 })
  const findings = useQuery({ queryKey: ['findings', 'open'], queryFn: () => getFindings('open'), enabled: can('reconcile:read') })
  const runs = useQuery({ queryKey: ['monitoringRuns'], queryFn: getMonitoringRuns, enabled: can('reconcile:read') })
  const recon = useQuery({ queryKey: ['reconciliationSummary'], queryFn: getReconciliationSummary, enabled: can('reconcile:read') })
  const urgent = (findings.data || []).filter((f) => f.severity === 'critical' || f.severity === 'high')
  const lastRun = runs.data?.[0]

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      {can('workflow:approve') && (
        <Link to="/dashboard/workflows" className="card hover:shadow-md">
          <div className="text-sm text-gray-500 dark:text-gray-400">{t('pages.dashboard.approvals')}</div>
          <div className="text-3xl font-bold">{approvals.data?.length ?? '-'}</div>
          <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">
            {t('pages.dashboard.riskyRequests', { count: (approvals.data || []).filter((w) => w.risk && (w.risk.level === 'high' || w.risk.level === 'critical')).length })}
          </div>
        </Link>
      )}
      {can('reconcile:read') && (
        <Link to="/dashboard/monitoring" className="card hover:shadow-md">
          <div className="text-sm text-gray-500 dark:text-gray-400">{t('pages.dashboard.monitoringAlerts')}</div>
          <div className={`text-3xl font-bold ${urgent.length ? 'text-red-600 dark:text-red-400' : ''}`}>{urgent.length}</div>
          <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">
            {t('pages.dashboard.urgentFindings', { total: findings.data?.length ?? 0 })}
            {lastRun?.finished_at && t('pages.dashboard.reportDate', { date: formatLocalDate(lastRun.finished_at) })}
          </div>
        </Link>
      )}
      {can('reconcile:read') && (
        <Link to="/dashboard/reconciliation" className="card hover:shadow-md">
          <div className="text-sm text-gray-500 dark:text-gray-400">{t('pages.dashboard.openDiscrepancies')}</div>
          <div className="text-3xl font-bold">{recon.data?.open_total ?? '-'}</div>
          <div className="text-xs text-gray-500 dark:text-gray-400 mt-1">
            {t('pages.dashboard.criticalCount', { count: recon.data?.open_by_severity?.critical ?? 0 })}
            {recon.data?.last_job?.started_at && t('pages.dashboard.comparisonDate', { date: formatLocalDate(recon.data.last_job.started_at) })}
          </div>
        </Link>
      )}
      {can('workflow:read') && (
        <div className="card lg:col-span-3 p-0">
          <div className="px-4 pt-3 font-semibold">{t('pages.dashboard.recentRequests')}</div>
          <table className="w-full text-sm">
            <tbody className="divide-y">
              {(requests.data || []).slice(0, 6).map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-2">{REQUEST_TYPES[r.request_type] || r.request_type}</td>
                  <td className="px-4 py-2 font-medium">{r.display_name || r.account_id}</td>
                  <td className="px-4 py-2 text-gray-500 dark:text-gray-400">{t('pages.dashboard.by')}{' '}{r.requested_by}</td>
                  <td className="px-4 py-2">{REQUEST_STATUS[r.status] || r.status}</td>
                  <td className="px-4 py-2 text-gray-500 dark:text-gray-400">{r.created_at ? formatLocalDate(r.created_at) : '-'}</td>
                </tr>
              ))}
              {(requests.data || []).length === 0 && <tr><td className="px-4 py-3 text-gray-500 dark:text-gray-400">{t('pages.dashboard.noRequests')}</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      {urgent.length > 0 && (
        <div className="card lg:col-span-3 space-y-1">
          <div className="font-semibold">{t('pages.dashboard.priorityAlerts')}</div>
          {urgent.slice(0, 5).map((f) => (
            <div key={f.id} className="text-sm flex gap-2">
              <span className={`px-2 rounded text-xs ${f.severity === 'critical' ? 'bg-red-600 text-white' : 'bg-orange-100 dark:bg-orange-900/40 text-orange-800 dark:text-orange-300'}`}>{f.priority}</span>
              <span className="text-gray-500 dark:text-gray-400">{f.kind_label}</span> {f.summary}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// Mapping type de connecteur -> icone Lucide (pour la grille du dashboard)
const connectorTypeIcons: Record<string, any> = {
  ldap: Globe,
  erp: Database,
  sql: Database,
  iga: Server,
  midpoint: Server,
}

// Mapping type de connecteur -> couleur Tailwind (pour les cartes du dashboard)
const connectorTypeColors: Record<string, string> = {
  ldap: 'blue',
  erp: 'orange',
  sql: 'purple',
  iga: 'indigo',
  midpoint: 'indigo',
}

export default function Dashboard() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [testingConnectors, setTestingConnectors] = useState(false)
  const { data: status } = useQuery({
    queryKey: ['systemStatus'],
    queryFn: getSystemStatus,
    refetchInterval: 30000,
  })

  // Les connecteurs relevent de la configuration : RH et managers ne les voient pas
  // (sans config:read, l'API repond 403 et la liste paraissait vide).
  const can = useAuthStore((s) => s.can)
  const canReadConfig = can('config:read')
  const canWriteConfig = can('config:write')
  const { data: connectorsList, refetch: refetchConnectors } = useQuery({
    queryKey: ['connectors'],
    queryFn: () => getConnectors(),
    enabled: canReadConfig,
    refetchInterval: 60000,
  })

  const getHealthColor = (health: string) => {
    switch (health) {
      case 'healthy':
        return 'text-green-500 dark:text-green-400'
      case 'unhealthy':
      case 'error':
        return 'text-red-500 dark:text-red-400'
      default:
        return 'text-yellow-500 dark:text-yellow-400'
    }
  }

  const getHealthBg = (health: string) => {
    switch (health) {
      case 'healthy':
        return 'bg-green-50 dark:bg-green-900/40 border-green-200 dark:border-green-700'
      case 'unhealthy':
      case 'error':
        return 'bg-red-50 dark:bg-red-900/40 border-red-200 dark:border-red-700'
      default:
        return 'bg-yellow-50 dark:bg-yellow-900/40 border-yellow-200 dark:border-yellow-700'
    }
  }

  const getHealthIcon = (health: string) => {
    switch (health) {
      case 'healthy':
        return <CheckCircle className="w-5 h-5 text-green-500 dark:text-green-400" />
      case 'unhealthy':
      case 'error':
        return <XCircle className="w-5 h-5 text-red-500 dark:text-red-400" />
      default:
        return <Clock className="w-5 h-5 text-yellow-500 dark:text-yellow-400" />
    }
  }

  const getHealthLabel = (health: string) => {
    switch (health) {
      case 'healthy':
        return t('pages.dashboard.connected')
      case 'unhealthy':
      case 'error':
        return t('common.error')
      default:
        return t('common.unknown')
    }
  }

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100">{t('nav.dashboard')}</h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">
            {t('pages.dashboard.description')}
          </p>
        </div>
        <div
          className={`flex items-center px-4 py-2 rounded-lg ${
            status?.provisioning_enabled
              ? 'bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300'
              : 'bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300'
          }`}
        >
          <ActivityIcon className="w-5 h-5 mr-2" />
          {status?.provisioning_enabled ? t('pages.dashboard.systemActive') : t('pages.dashboard.systemStopped')}
        </div>
      </div>

      <Activity />

      {/* Connectors Grid */}
      {canReadConfig && (
      <div>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold flex items-center">
            <Plug className="w-5 h-5 mr-2" />
            {t('pages.dashboard.connectors')}
          </h2>
          {canWriteConfig && (
          <button
            onClick={async () => {
              setTestingConnectors(true)
              try {
                await runHealthChecks()
                await refetchConnectors()
              } catch (error) {
                console.error(t('pages.dashboard.healthError'), error)
              } finally {
                setTestingConnectors(false)
              }
            }}
            disabled={testingConnectors}
            className="flex items-center px-3 py-1.5 text-sm bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 rounded-lg transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 mr-1.5 ${testingConnectors ? 'animate-spin' : ''}`} />
            {testingConnectors ? t('pages.dashboard.testing') : t('pages.dashboard.testAll')}
          </button>
          )}
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
          {connectorsList && connectorsList.map((conn: any) => {
            const Icon = connectorTypeIcons[conn.connector_subtype] || connectorTypeIcons[conn.connector_type] || Database
            const color = connectorTypeColors[conn.connector_subtype] || connectorTypeColors[conn.connector_type] || 'gray'
            return (
              <div
                key={conn.id}
                onClick={() => navigate('/dashboard/connectors')}
                className={`border rounded-lg p-4 cursor-pointer hover:shadow-md transition-shadow ${getHealthBg(conn.last_health_status)}`}
              >
                <div className="flex items-start justify-between mb-3">
                  <div className={`w-10 h-10 rounded-lg flex items-center justify-center bg-${color}-100`}>
                    <Icon className={`w-5 h-5 text-${color}-600`} />
                  </div>
                  {getHealthIcon(conn.last_health_status)}
                </div>
                <h3 className="font-semibold text-gray-900 dark:text-gray-100 text-sm">{conn.display_name}</h3>
                <p className="text-xs text-gray-500 dark:text-gray-400 mt-0.5">{conn.connector_subtype?.toUpperCase()}</p>
                <div className="mt-2 flex items-center">
                  <span className={`text-xs font-medium ${getHealthColor(conn.last_health_status)}`}>
                    {getHealthLabel(conn.last_health_status)}
                  </span>
                  {conn.last_health_check && (
                    <span className="text-xs text-gray-400 ml-auto">
                      {formatLocalDate(conn.last_health_check, { timeStyle: 'short' })}
                    </span>
                  )}
                </div>
              </div>
            )
          })}
          {(!connectorsList || connectorsList.length === 0) && (
            <div className="col-span-full text-center py-8 text-gray-500 dark:text-gray-400">
              <Plug className="w-8 h-8 mx-auto mb-2 opacity-50" />
              <p>{t('connectors.noConnectors')}</p>
              {canWriteConfig && (
                <button
                  onClick={() => navigate('/dashboard/connectors')}
                  className="mt-2 text-blue-600 dark:text-blue-400 hover:text-blue-700 dark:hover:text-blue-200 text-sm"
                >
                  {t('connectors.addConnector')}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      )}

      {/* Services MidPoint */}
      <div className="card">
        <h2 className="text-lg font-semibold mb-4 flex items-center">
          <Server className="w-5 h-5 mr-2" />
          {t('pages.dashboard.midpoint')}
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {status?.services_status &&
            Object.entries(status.services_status).map(
              ([name, serviceStatus]: [string, any]) => (
                <div
                  key={name}
                  className="flex items-center justify-between p-3 bg-gray-50 dark:bg-gray-800 rounded-lg"
                >
                  <span className="font-medium capitalize text-sm">{name}</span>
                  <div className={`flex items-center ${getHealthColor(serviceStatus)}`}>
                    {getHealthIcon(serviceStatus)}
                    <span className="ml-1.5 capitalize text-sm">{serviceStatus}</span>
                  </div>
                </div>
              )
            )}
        </div>
      </div>

    </div>
  )
}
