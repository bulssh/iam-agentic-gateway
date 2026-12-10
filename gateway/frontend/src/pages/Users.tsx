/**
 * Users.tsx - Comptes de la console (reserve a l'administrateur).
 *
 * - Liste des comptes, roles, etat (actif, verrouille, mot de passe a changer)
 * - Creation avec mot de passe provisoire (a changer a la premiere connexion)
 * - Modification des roles de la matrice RBAC (ai_agent n'est pas attribuable)
 * - Reinitialisation du mot de passe, fermeture des sessions, desactivation
 * - Rappel de la matrice : roles et permissions
 */
import { formatLocalDate } from '../i18n/format'
import { useTranslation } from 'react-i18next'
import i18n from '../i18n'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ApprovalRole,
  GatewayUser,
  createGatewayUser,
  deleteGatewayUser,
  getAvailableRoles,
  listGatewayUsers,
  resetGatewayUserPassword,
  revokeGatewayUserSessions,
  updateUserRoles,
} from '../lib/api'
import { useAuthStore } from '../store/auth'
import { Edit2, KeyRound, LogOut, RefreshCw, Save, Shield, Trash2, UserPlus, Users, X } from 'lucide-react'

const ROLE_COLORS: Record<string, string> = {
  admin: 'bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300',
  iam_engineer: 'bg-yellow-100 dark:bg-yellow-900/40 text-yellow-800 dark:text-yellow-300',
  manager: 'bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300',
  hr: 'bg-blue-100 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300',
  auditor: 'bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300',
  ai_agent: 'bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-200',
}

const errorMessage = (err: any) => {
  const detail = err?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((d: any) => d.msg).join(', ')
  return detail || i18n.t('pages.users.unexpected')
}

function RolePicker({
  roles,
  selected,
  onToggle,
}: {
  roles: ApprovalRole[]
  selected: string[]
  onToggle: (role: string) => void
}) {
  return (
    <div className="flex flex-wrap gap-1">
      {roles
        .filter((r) => r.assignable)
        .map((role) => (
          <button
            type="button"
            key={role.name}
            onClick={() => onToggle(role.name)}
            title={role.description}
            className={`px-2 py-1 rounded text-xs transition-colors ${
              selected.includes(role.name)
                ? ROLE_COLORS[role.name] || 'bg-gray-100 dark:bg-gray-800 text-gray-700 dark:text-gray-200'
                : 'bg-gray-50 dark:bg-gray-800 text-gray-400 border border-dashed border-gray-300 dark:border-gray-700'
            }`}
          >
            {role.display_name}
          </button>
        ))}
    </div>
  )
}

export default function UsersPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const me = useAuthStore((s) => s.user)
  const [showCreate, setShowCreate] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [editRoles, setEditRoles] = useState<string[]>([])
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [newUser, setNewUser] = useState({ username: '', email: '', password: '', full_name: '', roles: [] as string[] })

  const { data: users = [], isFetching, refetch } = useQuery({ queryKey: ['gatewayUsers'], queryFn: listGatewayUsers })
  const { data: roles = [] } = useQuery({ queryKey: ['rbacRoles'], queryFn: getAvailableRoles })
  const roleName = (name: string) => roles.find((r) => r.name === name)?.display_name || name

  const done = (text: string) => {
    setNotice({ kind: 'ok', text })
    queryClient.invalidateQueries({ queryKey: ['gatewayUsers'] })
  }
  const failed = (err: any) => setNotice({ kind: 'error', text: errorMessage(err) })

  const createMutation = useMutation({
    mutationFn: createGatewayUser,
    onSuccess: (u) => {
      setShowCreate(false)
      setNewUser({ username: '', email: '', password: '', full_name: '', roles: [] })
      done(t('pages.users.created', { username: u.username }))
    },
    onError: failed,
  })
  const rolesMutation = useMutation({
    mutationFn: ({ username, roles }: { username: string; roles: string[] }) => updateUserRoles(username, roles),
    onSuccess: (_, v) => {
      setEditing(null)
      done(t('pages.users.rolesChanged', { username: v.username }))
    },
    onError: failed,
  })
  const resetMutation = useMutation({
    mutationFn: resetGatewayUserPassword,
    onSuccess: (r) =>
      done(t('pages.users.temporaryPassword', { username: r.username, password: r.temporary_password })),
    onError: failed,
  })
  const revokeMutation = useMutation({
    mutationFn: revokeGatewayUserSessions,
    onSuccess: (_, username) => done(t('pages.users.sessionsRevoked', { username: username })),
    onError: failed,
  })
  const deactivateMutation = useMutation({
    mutationFn: deleteGatewayUser,
    onSuccess: (_, username) => done(t('pages.users.deactivated', { username: username })),
    onError: failed,
  })

  const toggle = (list: string[], role: string) =>
    list.includes(role) ? list.filter((r) => r !== role) : [...list, role]

  const status = (u: GatewayUser) => {
    if (!u.is_active) return <span className="badge-danger">{t('common.disabled')}</span>
    if (u.locked_until && new Date(u.locked_until) > new Date()) return <span className="badge-warning">{t('pages.users.locked')}</span>
    if (u.must_change_password) return <span className="badge-info">{t('pages.users.mustChange')}</span>
    return <span className="badge-success">{t('pages.users.active')}</span>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
            <Users className="w-7 h-7 text-blue-500 dark:text-blue-400" />
            {t('pages.users.title')}
          </h1>
          <p className="text-gray-500 dark:text-gray-400 mt-1">{t('pages.users.description')}</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => refetch()} className="btn-secondary flex items-center gap-2">
            <RefreshCw className={`w-4 h-4 ${isFetching ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
          <button onClick={() => setShowCreate(true)} className="btn-primary flex items-center gap-2">
            <UserPlus className="w-4 h-4" />
            {t('pages.users.newUser')}
          </button>
        </div>
      </div>

      {notice && (
        <div
          className={`p-4 rounded-lg text-sm flex justify-between items-start gap-4 ${
            notice.kind === 'ok' ? 'bg-green-50 dark:bg-green-900/40 text-green-800 dark:text-green-300' : 'bg-red-50 dark:bg-red-900/40 text-red-700 dark:text-red-300'
          }`}
        >
          <span className="break-all">{notice.text}</span>
          <button onClick={() => setNotice(null)} aria-label={t('common.close')}>
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 dark:bg-gray-800 text-left text-gray-500 dark:text-gray-400">
            <tr>
              <th className="px-4 py-3">{t('pages.users.account')}</th>
              <th className="px-4 py-3">{t('common.email')}</th>
              <th className="px-4 py-3">{t('pages.users.roles')}</th>
              <th className="px-4 py-3">{t('common.status')}</th>
              <th className="px-4 py-3">{t('pages.users.lastLogin')}</th>
              <th className="px-4 py-3 text-right">{t('common.actions')}</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {users.map((u) => (
              <tr key={u.id} className={u.is_active ? '' : 'opacity-60'}>
                <td className="px-4 py-3">
                  <div className="font-medium">{u.username}</div>
                  <div className="text-xs text-gray-500 dark:text-gray-400">{u.full_name || '-'}</div>
                </td>
                <td className="px-4 py-3">{u.email}</td>
                <td className="px-4 py-3">
                  {editing === u.username ? (
                    <RolePicker roles={roles} selected={editRoles} onToggle={(r) => setEditRoles(toggle(editRoles, r))} />
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {u.roles.map((r) => (
                        <span key={r} className={`px-2 py-1 rounded text-xs ${ROLE_COLORS[r] || 'bg-gray-100 dark:bg-gray-800'}`}>
                          {roleName(r)}
                        </span>
                      ))}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">{status(u)}</td>
                <td className="px-4 py-3 text-gray-500 dark:text-gray-400">
                  {u.last_login ? formatLocalDate(u.last_login) : t('pages.users.never')}
                </td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-1">
                    {editing === u.username ? (
                      <>
                        <button
                          className="p-2 text-green-600 dark:text-green-400 hover:bg-green-50 dark:hover:bg-green-800/50 rounded"
                          title={t('common.save')}
                          onClick={() => rolesMutation.mutate({ username: u.username, roles: editRoles })}
                        >
                          <Save className="w-4 h-4" />
                        </button>
                        <button className="p-2 text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 rounded" title={t('common.cancel')} onClick={() => setEditing(null)}>
                          <X className="w-4 h-4" />
                        </button>
                      </>
                    ) : (
                      u.is_active && (
                        <>
                          <button
                            className="p-2 text-blue-600 dark:text-blue-400 hover:bg-blue-50 dark:hover:bg-blue-800/50 rounded"
                            title={t('pages.users.editRoles')}
                            onClick={() => {
                              setEditing(u.username)
                              setEditRoles(u.roles)
                            }}
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                          <button
                            className="p-2 text-amber-600 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-800/50 rounded"
                            title={t('pages.users.resetPassword')}
                            onClick={() => confirm(t('pages.users.resetPrompt', { username: u.username })) && resetMutation.mutate(u.username)}
                          >
                            <KeyRound className="w-4 h-4" />
                          </button>
                          <button
                            className="p-2 text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-700 rounded"
                            title={t('pages.users.revokeSessions')}
                            onClick={() => revokeMutation.mutate(u.username)}
                          >
                            <LogOut className="w-4 h-4" />
                          </button>
                          {u.username !== me?.username && (
                            <button
                              className="p-2 text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-800/50 rounded"
                              title={t('users.disable')}
                              onClick={() => confirm(t('pages.users.disablePrompt', { username: u.username })) && deactivateMutation.mutate(u.username)}
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          )}
                        </>
                      )
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h3 className="font-semibold mb-4 flex items-center gap-2">
          <Shield className="w-5 h-5 text-blue-600 dark:text-blue-400" />
          {t('pages.users.roleMatrix')}
        </h3>
        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
          {roles.map((role) => (
            <div key={role.name} className="border rounded-lg p-4">
              <div className="flex items-center justify-between mb-2">
                <span className={`px-2 py-1 rounded text-xs font-medium ${ROLE_COLORS[role.name] || 'bg-gray-100 dark:bg-gray-800'}`}>
                  {role.display_name}
                </span>
                {role.level > 0 && <span className="text-xs text-gray-500 dark:text-gray-400">{t('pages.users.approvalLevel')}{' '}{role.level}</span>}
              </div>
              <p className="text-sm text-gray-600 dark:text-gray-300 mb-2">{role.description}</p>
              <p className="text-xs text-gray-400">{role.permissions.join(' · ')}</p>
            </div>
          ))}
        </div>
      </div>

      {showCreate && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
          <form
            className="bg-white dark:bg-gray-900 rounded-xl p-6 w-full max-w-md space-y-4"
            onSubmit={(e) => {
              e.preventDefault()
              createMutation.mutate(newUser)
            }}
          >
            <h2 className="text-lg font-semibold">{t('pages.users.newUser')}</h2>
            <input className="input" placeholder={t('users.username')} required value={newUser.username}
              onChange={(e) => setNewUser({ ...newUser, username: e.target.value })} />
            <input className="input" placeholder={t('users.fullName')} value={newUser.full_name}
              onChange={(e) => setNewUser({ ...newUser, full_name: e.target.value })} />
            <input className="input" type="email" placeholder={t('common.email')} required value={newUser.email}
              onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} />
            <input className="input" type="password" placeholder={t('pages.users.temporaryPlaceholder')}
              required minLength={12} value={newUser.password}
              onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} />
            <div>
              <p className="text-sm text-gray-600 dark:text-gray-300 mb-2">{t('pages.users.roles')}</p>
              <RolePicker roles={roles} selected={newUser.roles}
                onToggle={(r) => setNewUser({ ...newUser, roles: toggle(newUser.roles, r) })} />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => setShowCreate(false)}>{t('common.cancel')}</button>
              <button type="submit" className="btn-primary" disabled={newUser.roles.length === 0 || createMutation.isPending}>
                {t('common.create')}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
