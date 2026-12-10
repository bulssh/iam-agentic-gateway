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
import Modal from '../components/Modal'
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
  health === 'healthy' ? 'Connecte' : health === 'unhealthy' || health === 'error' ? 'Erreur' : 'Non teste'

export default function Settings() {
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
        <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
          <SettingsIcon className="w-8 h-8 text-gray-600" />
          Parametres
        </h1>
        <p className="text-gray-600 mt-1">
          Configuration et controle du systeme
        </p>
      </div>

      {/* System Status */}
      <div className="card">
        <h2 className="text-lg font-semibold mb-4 flex items-center gap-2">
          <Power className="w-5 h-5" />
          Etat du systeme
        </h2>

        <div className="flex items-center justify-between p-4 bg-gray-50 rounded-lg mb-4">
          <div>
            <p className="font-medium">Provisionnement</p>
            <p className="text-sm text-gray-600">
              {statusLoading || !status
                ? 'Lecture de l\'etat...'
                : enabled
                  ? 'Le systeme traite les operations normalement'
                  : 'Le systeme est en pause - aucune operation traitee'}
            </p>
          </div>
          {status && (
            <div
              className={`px-4 py-2 rounded-lg font-medium ${
                enabled ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'
              }`}
            >
              {enabled ? 'Actif' : 'Arrete'}
            </div>
          )}
        </div>

        {canControl && status && (
          <div className="flex gap-4">
            {enabled ? (
              <button
                aria-haspopup="dialog" onClick={() => { stopMutation.reset(); setConfirmStop(true) }}
                className="btn-danger flex items-center gap-2"
              >
                <AlertTriangle className="w-5 h-5" />
                Arret d'urgence
              </button>
            ) : (
              <button
                onClick={() => resumeMutation.mutate()}
                disabled={resumeMutation.isPending}
                className="btn-primary flex items-center gap-2"
              >
                <Play className="w-5 h-5" />
                Reprendre le provisionnement
              </button>
            )}
          </div>
        )}

        {/* Emergency stop confirmation */}
        {canControl && confirmStop && (
          <Modal titleId="emergency-confirm-title" onClose={() => setConfirmStop(false)}
            className="w-[calc(100%_-_2rem)] max-w-md p-6 rounded-xl border border-red-200">
            <h2 id="emergency-confirm-title" data-dialog-title tabIndex={-1} className="text-red-700 font-medium mb-3">
              Etes-vous sur de vouloir arreter le systeme?
            </h2>
            <p className="text-red-700 text-sm mb-4">
              Toutes les operations en cours seront suspendues. Les nouvelles
              requetes seront rejetees.
            </p>
            {stopMutation.isError && <p role="alert" className="text-red-700 mb-3">Erreur lors de l’arrêt d’urgence.</p>}
            <div className="flex gap-3">
              <button
                onClick={() => setConfirmStop(false)}
                className="btn-secondary"
              >
                Annuler
              </button>
              <button
                onClick={() => stopMutation.mutate()}
                disabled={stopMutation.isPending}
                className="btn-danger"
              >
                {stopMutation.isPending ? 'Arret en cours...' : 'Confirmer l\'arret'}
              </button>
            </div>
          </Modal>
        )}
      </div>

      {/* Connectors */}
      {canReadConfig && (
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold flex items-center gap-2">
              <Database className="w-5 h-5" />
              Connecteurs
            </h2>
            {canWriteConfig && (
              <button
                onClick={() => healthMutation.mutate()}
                disabled={healthMutation.isPending}
                className="btn-secondary flex items-center gap-2"
              >
                <RefreshCw className={`w-4 h-4 ${healthMutation.isPending || connectorsFetching ? 'animate-spin' : ''}`} />
                Tester
              </button>
            )}
          </div>

          <div className="space-y-3">
            {(connectors || []).map((conn: any) => {
              const health = conn.last_health_status
              const ok = health === 'healthy'
              const ko = health === 'unhealthy' || health === 'error'
              return (
                <div key={conn.id} className="flex items-center justify-between p-4 bg-gray-50 rounded-lg">
                  <div className="flex items-center gap-3">
                    <Database className="w-5 h-5 text-gray-600" />
                    <div>
                      <p className="font-medium">{conn.display_name}</p>
                      <p className="text-xs text-gray-600">{conn.connector_subtype?.toUpperCase()}</p>
                    </div>
                  </div>
                  <div className={`flex items-center gap-2 ${ok ? 'text-green-800' : ko ? 'text-red-700' : 'text-yellow-800'}`}>
                    {ok ? <CheckCircle className="w-5 h-5" /> : ko ? <XCircle className="w-5 h-5" /> : <Clock className="w-5 h-5" />}
                    <span>{healthLabel(health)}</span>
                  </div>
                </div>
              )
            })}
            {connectors && connectors.length === 0 && (
              <p className="text-sm text-gray-600">Aucun connecteur configure.</p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
