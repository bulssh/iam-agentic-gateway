/**
 * Identities.tsx - Miroir des identites (reference de la gateway).
 *
 * Liste filtrable, fiche d'une identite (droits par cible, demandes passees),
 * synchronisation depuis MidPoint (lecture seule cote MidPoint).
 */
import Modal from '../components/Modal'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Identity, getIdentity, listIdentities, syncIdentities } from '../lib/api'
import { useAuthStore } from '../store/auth'
import { RefreshCw, Search, Users } from 'lucide-react'

const STATUS: Record<string, string> = {
  active: 'badge-success',
  disabled: 'badge-warning',
  deleted: 'badge-danger',
}

function IdentityDetail({ username, onClose }: { username: string; onClose: () => void }) {
  const { data } = useQuery({ queryKey: ['identity', username], queryFn: () => getIdentity(username) })
  if (!data) return null
  return (
    <Modal titleId="identity-detail-title" onClose={onClose} closeOnBackdrop
      className="w-[calc(100%_-_2rem)] max-w-2xl rounded-xl shadow-xl overflow-y-auto">
      <div className="p-6 space-y-4">
        <div className="flex justify-between">
          <div>
            <h2 id="identity-detail-title" data-dialog-title tabIndex={-1} className="text-lg font-semibold">{data.first_name} {data.last_name}</h2>
            <p className="text-sm text-gray-600">{data.username} · {data.job_title || '-'} · {data.department || '-'}</p>
          </div>
          <span className={STATUS[data.status] || 'badge'}>{data.status}</span>
        </div>
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <div><dt className="text-gray-600">Manager</dt><dd>{data.manager || '-'}</dd></div>
          <div><dt className="text-gray-600">Email</dt><dd>{data.email || '-'}</dd></div>
          <div><dt className="text-gray-600">Arrivee</dt><dd>{data.hire_date || '-'}</dd></div>
          <div><dt className="text-gray-600">Depart</dt><dd>{data.end_date || '-'}{data.delete_after && ` (suppression le ${data.delete_after})`}</dd></div>
          <div><dt className="text-gray-600">Derniere connexion</dt><dd>{data.last_login_at ? new Date(data.last_login_at).toLocaleDateString('fr-FR') : '-'}</dd></div>
        </dl>
        <div>
          <h3 id="identity-access-title" className="font-semibold mb-2">Droits ({data.entitlements.length})</h3>
          <table aria-labelledby="identity-access-title" className="w-full text-sm">
            <tbody className="divide-y">
              {data.entitlements.map((e) => (
                <tr key={`${e.target_system}:${e.entitlement}`}>
                  <td className="py-1 pr-4 text-gray-600">{e.target_system}</td>
                  <td className="py-1 pr-4 font-mono text-xs">{e.entitlement}</td>
                  <td className="py-1 text-gray-600">{e.role || e.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div>
          <h3 className="font-semibold mb-2">Demandes</h3>
          {data.requests.length === 0 && <p className="text-sm text-gray-600">Aucune demande.</p>}
          <ul className="text-sm space-y-1">
            {data.requests.map((r) => (
              <li key={r.id}>{r.request_type} · {r.status} · par {r.requested_by} · {r.created_at ? new Date(r.created_at).toLocaleDateString('fr-FR') : ''}</li>
            ))}
          </ul>
        </div>
        <div className="flex justify-end"><button className="btn-secondary" onClick={onClose}>Fermer</button></div>
      </div>
    </Modal>
  )
}

export default function Identities() {
  const queryClient = useQueryClient()
  const can = useAuthStore((s) => s.can)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const { data = [], isFetching } = useQuery({
    queryKey: ['identities', search, status],
    queryFn: () => listIdentities({ search: search || undefined, status: status || undefined }),
  })
  const sync = useMutation({
    mutationFn: syncIdentities,
    onSuccess: (s) => {
      setNotice(`Synchronisation MidPoint : ${s.created} creees, ${s.updated} mises a jour, ${s.missing_in_midpoint} absentes de MidPoint.`)
      queryClient.invalidateQueries({ queryKey: ['identities'] })
    },
    onError: (e: any) => setNotice(e?.response?.data?.detail || 'Synchronisation impossible'),
  })

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Users className="w-7 h-7 text-blue-500" /> Identites
          </h1>
          <p className="text-gray-600 mt-1">Reference de la gateway : employes, managers, droits par cible</p>
        </div>
        {can('reconcile:run') && (
          <button className="btn-secondary flex items-center gap-2" onClick={() => sync.mutate()} disabled={sync.isPending}>
            <RefreshCw className={`w-4 h-4 ${sync.isPending ? 'animate-spin' : ''}`} /> Synchroniser depuis MidPoint
          </button>
        )}
      </div>
      {notice && <div className="bg-blue-50 text-blue-800 p-3 rounded text-sm">{notice}</div>}
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-600" />
          <input className="input pl-9" aria-label="Rechercher une identité" placeholder="Nom ou identifiant" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <select aria-label="Statut de l’identité" className="input w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Tous les statuts</option>
          <option value="active">Actives</option>
          <option value="disabled">Desactivees</option>
          <option value="deleted">Supprimees</option>
        </select>
      </div>
      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-left text-gray-600">
            <tr>
              <th scope="col" className="px-4 py-3">Nom</th>
              <th scope="col" className="px-4 py-3">Service</th>
              <th scope="col" className="px-4 py-3">Poste</th>
              <th scope="col" className="px-4 py-3">Manager</th>
              <th scope="col" className="px-4 py-3">Statut</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {data.map((i: Identity) => (
              <tr key={i.id} className="hover:bg-gray-50 cursor-pointer" onClick={() => setSelected(i.username)}>
                <td className="px-4 py-3">
                  <button type="button" aria-haspopup="dialog" className="font-medium text-left hover:underline">{i.first_name} {i.last_name}</button>
                  <div className="text-xs text-gray-600">{i.username}</div>
                </td>
                <td className="px-4 py-3">{i.department || '-'}</td>
                <td className="px-4 py-3">{i.job_title || '-'}</td>
                <td className="px-4 py-3">{i.manager || '-'}</td>
                <td className="px-4 py-3"><span className={STATUS[i.status] || 'badge'}>{i.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!isFetching && data.length === 0 && <p className="p-6 text-sm text-gray-600">Aucune identite.</p>}
      </div>
      {selected && <IdentityDetail username={selected} onClose={() => setSelected(null)} />}
    </div>
  )
}
