/**
 * Identities.tsx - Miroir des identites (reference de la gateway).
 *
 * Liste filtrable, fiche d'une identite (droits par cible, demandes passees),
 * synchronisation depuis MidPoint (lecture seule cote MidPoint).
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Identity, getIdentity, listIdentities, syncIdentities } from '../lib/api'
import { useAuthStore } from '../store/auth'
import { RefreshCw, Search, Users } from 'lucide-react'

const STATUS: Record<string, string> = {
  active: 'badge-success',
  disabled: 'badge-warning',
  deleted: 'badge-danger',
  left: 'badge-warning',
}

function IdentityDetail({ username, onClose }: { username: string; onClose: () => void }) {
  const { t } = useTranslation()
  const { data, isError, refetch } = useQuery({ queryKey: ['identity', username], queryFn: () => getIdentity(username) })
  if (isError) return (
    <div role="alert" className="card">
      {t('pages.identities.readFailed')}{' '}
      <button className="btn-secondary" onClick={() => refetch()}>{t('pages.identities.retry')}</button>
      <button className="btn-secondary" onClick={onClose}>{t('common.close')}</button>
    </div>
  )
  if (!data) return null
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50" onClick={onClose}>
      <div className="bg-white dark:bg-gray-900 rounded-xl p-6 w-full max-w-2xl max-h-[90vh] overflow-y-auto space-y-4" onClick={(e) => e.stopPropagation()}>
        <div className="flex justify-between">
          <div>
            <h2 className="text-lg font-semibold">{data.first_name} {data.last_name}</h2>
            <p className="text-sm text-gray-500 dark:text-gray-400">{data.username} · {data.job_title || '-'} · {data.department || '-'}</p>
          </div>
          <span className={STATUS[data.status] || 'badge'}>{t('pages.identities.status.' + data.status, { defaultValue: data.status })}</span>
        </div>
        <dl className="grid grid-cols-2 gap-2 text-sm">
          <div><dt className="text-gray-500 dark:text-gray-400">{t('workflows.manager')}</dt><dd>{data.manager || '-'}</dd></div>
          <div><dt className="text-gray-500 dark:text-gray-400">{t('common.email')}</dt><dd>{data.email || '-'}</dd></div>
          <div><dt className="text-gray-500 dark:text-gray-400">{t('pages.identities.hireDate')}</dt><dd>{data.hire_date || '-'}</dd></div>
          <div><dt className="text-gray-500 dark:text-gray-400">{t('pages.identities.endDate')}</dt><dd>{data.end_date || '-'}{data.delete_after && ' ' + t('pages.identities.deleteDate', { date: data.delete_after })}</dd></div>
          <div><dt className="text-gray-500 dark:text-gray-400">{t('pages.identities.lastLogin')}</dt><dd>{data.last_login_at ? formatLocalDate(data.last_login_at, { dateStyle: 'short' }) : '-'}</dd></div>
        </dl>
        <div>
          <h3 className="font-semibold mb-2">{t('pages.identities.rightsTotal', { count: data.entitlements.length })}</h3>
          <table className="w-full text-sm">
            <tbody className="divide-y">
              {data.entitlements.map((e) => (
                <tr key={`${e.target_system}:${e.entitlement}`}>
                  <td className="py-1 pr-4 text-gray-500 dark:text-gray-400">{e.target_system}</td>
                  <td className="py-1 pr-4 font-mono text-xs">{e.entitlement}</td>
                  <td className="py-1 text-gray-500 dark:text-gray-400">{e.role || e.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div>
          <h3 className="font-semibold mb-2">{t('pages.identities.requests')}</h3>
          {data.requests.length === 0 && <p className="text-sm text-gray-500 dark:text-gray-400">{t('pages.identities.noRequests')}</p>}
          <ul className="text-sm space-y-1">
            {data.requests.map((r) => (
              <li key={r.id}>{t('pages.workflows.' + r.request_type, { defaultValue: r.request_type })} · {r.status}{' '}{t('pages.identities.createdBy')}{' '}{r.requested_by} · {r.created_at ? formatLocalDate(r.created_at, { dateStyle: 'short' }) : ''}</li>
            ))}
          </ul>
        </div>
        <div className="flex justify-end"><button className="btn-secondary" onClick={onClose}>{t('common.close')}</button></div>
      </div>
    </div>
  )
}

export default function Identities() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const can = useAuthStore((s) => s.can)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const { data = [], isFetching, isError, refetch } = useQuery({
    queryKey: ['identities', search, status],
    queryFn: () => listIdentities({ search: search || undefined, status: status || undefined }),
  })
  const sync = useMutation({
    mutationFn: syncIdentities,
    onSuccess: (s) => {
      setNotice(t('pages.identities.syncSummary', { created: s.created, updated: s.updated, missing: s.missing_in_midpoint }))
      queryClient.invalidateQueries({ queryKey: ['identities'] })
    },
    onError: (e: any) => setNotice(e?.response?.data?.detail || t('pages.identities.syncFailed')),
  })

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <Users className="w-7 h-7 text-blue-500 dark:text-blue-400" />{' '}{t('pages.identities.title')}
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">{t('pages.identities.description')}</p>
        </div>
        {can('reconcile:run') && (
          <button className="btn-secondary flex items-center gap-2" onClick={() => sync.mutate()} disabled={sync.isPending}>
            <RefreshCw className={`w-4 h-4 ${sync.isPending ? 'animate-spin' : ''}`} />{' '}{t('pages.identities.sync')}
          </button>
        )}
      </div>
      {notice && <div className="bg-blue-50 dark:bg-blue-900/40 text-blue-800 dark:text-blue-300 p-3 rounded text-sm">{notice}</div>}
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-400" />
          <input className="input pl-9" placeholder={t('pages.identities.search')} value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <select className="input w-48" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('pages.identities.allStatuses')}</option>
          <option value="active">{t('pages.identities.active')}</option>
          <option value="disabled">{t('pages.identities.disabled')}</option>
          <option value="left">{t('pages.identities.left')}</option>
          <option value="deleted">{t('pages.identities.deleted')}</option>
        </select>
      </div>
      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800 text-left text-gray-500 dark:text-gray-400">
            <tr>
              <th className="px-4 py-3">{t('common.name')}</th>
              <th className="px-4 py-3">{t('pages.identities.department')}</th>
              <th className="px-4 py-3">{t('pages.identities.jobTitle')}</th>
              <th className="px-4 py-3">{t('workflows.manager')}</th>
              <th className="px-4 py-3">{t('common.status')}</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {data.map((i: Identity) => (
              <tr key={i.id} className="hover:bg-gray-50 dark:hover:bg-gray-700 cursor-pointer" onClick={() => setSelected(i.username)}>
                <td className="px-4 py-3">
                  <div className="font-medium">{i.first_name} {i.last_name}</div>
                  <div className="text-xs text-gray-500 dark:text-gray-400">{i.username}</div>
                </td>
                <td className="px-4 py-3">{i.department || '-'}</td>
                <td className="px-4 py-3">{i.job_title || '-'}</td>
                <td className="px-4 py-3">{i.manager || '-'}</td>
                <td className="px-4 py-3"><span className={STATUS[i.status] || 'badge'}>{t('pages.identities.status.' + i.status, { defaultValue: i.status })}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
        {isError && (
          <div role="alert" className="p-6 text-sm">
            {t('pages.identities.readFailed')}{' '}
            <button className="btn-secondary" disabled={isFetching} onClick={() => refetch()}>{t('pages.identities.retry')}</button>
          </div>
        )}
        {!isError && !isFetching && data.length === 0 && <p className="p-6 text-sm text-gray-500 dark:text-gray-400">{t('pages.identities.empty')}</p>}
      </div>
      {selected && <IdentityDetail username={selected} onClose={() => setSelected(null)} />}
    </div>
  )
}
