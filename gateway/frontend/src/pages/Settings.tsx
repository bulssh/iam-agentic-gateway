/**
 * Settings.tsx - Page de parametres et controle du systeme.
 *
 * Sections :
 *   1. Etat du systeme : affiche si le provisionnement est actif ou arrete
 *      - Bouton "Arret d'urgence" avec dialogue de confirmation
 *      - Bouton "Reprendre" pour reactiver le provisionnement
 *      Les deux boutons ne s'affichent qu'avec la permission system:control.
 *   2. Connecteurs : les connecteurs configures et leur dernier test de sante
 *      (meme source que le tableau de bord). Relancer les tests demande config:write.
 *
 * Le statut est rafraichi toutes les 5 secondes pour un suivi en temps reel.
 */
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getSystemStatus,
  emergencyStop,
  resumeProvisioning,
  getConnectors,
  runHealthChecks,
} from '../lib/api'
import { useAuthStore } from '../store/auth'
import {
  Settings as SettingsIcon,
  AlertTriangle,
  Play,
  Power,
  Database,
  CheckCircle,
  XCircle,
  Clock,
  RefreshCw,
} from 'lucide-react'

const healthLabel = (health?: string) =>
  health === 'healthy' ? i18n.t('pages.settings.connected') : health === 'unhealthy' || health === 'error' ? i18n.t('common.error') : i18n.t('pages.settings.notTested')

export default function Settings() {
  const { t } = useTranslation()
  const [confirmStop, setConfirmStop] = useState(false)
  const queryClient = useQueryClient()
  const can = useAuthStore((s) => s.can)
  const canControl = can('system:control')
  const canReadConfig = can('config:read')
  const canWriteConfig = can('config:write')

  const { data: status, isLoading: statusLoading } = useQuery({
    queryKey: ['systemStatus'],
    queryFn: getSystemStatus,
    refetchInterval: 5000,
  })

  const { data: connectors, refetch: refetchConnectors, isFetching: connectorsFetching } = useQuery({
    queryKey: ['connectors'],
    queryFn: () => getConnectors(),
    enabled: canReadConfig,
  })

  const healthMutation = useMutation({
    mutationFn: runHealthChecks,
    onSettled: () => refetchConnectors(),
  })

  const stopMutation = useMutation({
    mutationFn: emergencyStop,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['systemStatus'] })
      setConfirmStop(false)
    },
  })

  const resumeMutation = useMutation({
    mutationFn: resumeProvisioning,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['systemStatus'] })
    },
  })

  const enabled = status?.provisioning_enabled

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
          <SettingsIcon className="w-8 h-8 text-gray-400" />
          {t('nav.settings')}
        </h1>
        <p className="text-gray-500 dark:text-gray-400 mt-1">
          {t('pages.settings.description')}
        </p>
      </div>

      {/* System Status */}
      <div className="card">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <Power className="w-5 h-5" />
          {t('pages.settings.systemStatus')}
        </h2>

        <div className="flex items-center justify-between p-4 bg-gray-50 dark:bg-gray-800 rounded-lg mb-4">
          <div>
            <p className="font-medium">{t('pages.settings.provisioning')}</p>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {statusLoading || !status
                ? t('pages.settings.loadingStatus')
                : enabled
                  ? t('pages.settings.running')
                  : t('pages.settings.paused')}
            </p>
          </div>
          {status && (
            <div
              className={`px-4 py-2 rounded-lg font-medium ${
                enabled ? 'bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300' : 'bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300'
              }`}
            >
              {enabled ? t('pages.settings.active') : t('pages.settings.stopped')}
            </div>
          )}
        </div>

        {canControl && status && (
          <div className="flex gap-4">
            {enabled ? (
              <button
                onClick={() => setConfirmStop(true)}
                className="btn-danger flex items-center gap-2"
              >
                <AlertTriangle className="w-5 h-5" />
                {t('nav.emergencyStop')}
              </button>
            ) : (
              <button
                onClick={() => resumeMutation.mutate()}
                disabled={resumeMutation.isPending}
                className="btn-primary flex items-center gap-2"
              >
                <Play className="w-5 h-5" />
                {t('pages.settings.resume')}
              </button>
            )}
          </div>
        )}

        {/* Emergency stop confirmation */}
        {canControl && confirmStop && (
          <div className="mt-4 p-4 bg-red-50 dark:bg-red-900/40 border border-red-200 dark:border-red-700 rounded-lg">
            <p className="text-red-700 dark:text-red-300 font-medium mb-3">
              {t('pages.settings.question')}
            </p>
            <p className="text-red-600 dark:text-red-400 text-sm mb-4">
              {t('pages.settings.effects')}
            </p>
            <div className="flex gap-3">
              <button
                onClick={() => stopMutation.mutate()}
                disabled={stopMutation.isPending}
                className="btn-danger"
              >
                {stopMutation.isPending ? t('pages.settings.stopping') : t('pages.settings.confirm')}
              </button>
              <button
                onClick={() => setConfirmStop(false)}
                className="btn-secondary"
              >
                {t('common.cancel')}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Connectors */}
      {canReadConfig && (
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold flex items-center gap-2">
              <Database className="w-5 h-5" />
              {t('nav.connectors')}
            </h2>
            {canWriteConfig && (
              <button
                onClick={() => healthMutation.mutate()}
                disabled={healthMutation.isPending}
                className="btn-secondary flex items-center gap-2"
              >
                <RefreshCw className={`w-4 h-4 ${healthMutation.isPending || connectorsFetching ? 'animate-spin' : ''}`} />
                {t('pages.settings.test')}
              </button>
            )}
          </div>

          <div className="space-y-3">
            {(connectors || []).map((conn: any) => {
              const health = conn.last_health_status
              const ok = health === 'healthy'
              const ko = health === 'unhealthy' || health === 'error'
              return (
                <div key={conn.id} className="flex items-center justify-between p-4 bg-gray-50 dark:bg-gray-800 rounded-lg">
                  <div className="flex items-center gap-3">
                    <Database className="w-5 h-5 text-gray-400" />
                    <div>
                      <p className="font-medium">{conn.display_name}</p>
                      <p className="text-xs text-gray-500 dark:text-gray-400">{conn.connector_subtype?.toUpperCase()}</p>
                    </div>
                  </div>
                  <div className={`flex items-center gap-2 ${ok ? 'text-green-600 dark:text-green-400' : ko ? 'text-red-600 dark:text-red-400' : 'text-yellow-600 dark:text-yellow-400'}`}>
                    {ok ? <CheckCircle className="w-5 h-5" /> : ko ? <XCircle className="w-5 h-5" /> : <Clock className="w-5 h-5" />}
                    <span>{healthLabel(health)}</span>
                  </div>
                </div>
              )
            })}
            {connectors && connectors.length === 0 && (
              <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.settings.noConnectors')}</p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
