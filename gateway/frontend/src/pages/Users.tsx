/**
 * Users.tsx - Comptes de la console (reserve a l'administrateur).
 *
 * - Liste des comptes, roles, etat (actif, verrouille, mot de passe a changer)
 * - Creation avec mot de passe provisoire (a changer a la premiere connexion)
 * - Modification des roles de la matrice RBAC (ai_agent n'est pas attribuable)
 * - Reinitialisation du mot de passe, fermeture des sessions, desactivation
 * - Rappel de la matrice : roles et permissions
 */
import Modal from '../components/Modal'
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
  admin: 'bg-red-100 text-red-700',
  iam_engineer: 'bg-yellow-100 text-yellow-800',
  manager: 'bg-green-100 text-green-700',
  hr: 'bg-blue-100 text-blue-700',
  auditor: 'bg-purple-100 text-purple-700',
  ai_agent: 'bg-gray-200 text-gray-700',
}

const errorMessage = (err: any) => {
  const detail = err?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((d: any) => d.msg).join(', ')
  return detail || 'Erreur inattendue'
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
            aria-pressed={selected.includes(role.name)}
            onClick={() => onToggle(role.name)}
            title={role.description}
            className={`px-2 py-1 rounded text-xs transition-colors ${
              selected.includes(role.name)
                ? ROLE_COLORS[role.name] || 'bg-gray-100 text-gray-700'
                : 'bg-gray-50 text-gray-600 border border-dashed border-gray-300'
            }`}
          >
            {role.display_name}
          </button>
        ))}
    </div>
  )
}

export default function UsersPage() {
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
      done(`Compte ${u.username} cree. Le mot de passe provisoire devra etre change a la premiere connexion.`)
    },
    onError: failed,
  })
  const rolesMutation = useMutation({
    mutationFn: ({ username, roles }: { username: string; roles: string[] }) => updateUserRoles(username, roles),
    onSuccess: (_, v) => {
      setEditing(null)
      done(`Roles de ${v.username} mis a jour.`)
    },
    onError: failed,
  })
  const resetMutation = useMutation({
    mutationFn: resetGatewayUserPassword,
    onSuccess: (r) =>
      done(`Mot de passe provisoire de ${r.username} : ${r.temporary_password} (affiche une seule fois, a transmettre de vive voix).`),
    onError: failed,
  })
  const revokeMutation = useMutation({
    mutationFn: revokeGatewayUserSessions,
    onSuccess: (_, username) => done(`Sessions de ${username} fermees.`),
    onError: failed,
  })
  const deactivateMutation = useMutation({
    mutationFn: deleteGatewayUser,
    onSuccess: (_, username) => done(`Compte ${username} desactive.`),
    onError: failed,
  })

  const toggle = (list: string[], role: string) =>
    list.includes(role) ? list.filter((r) => r !== role) : [...list, role]

  const status = (u: GatewayUser) => {
    if (!u.is_active) return <span className="badge-danger">Desactive</span>
    if (u.locked_until && new Date(u.locked_until) > new Date()) return <span className="badge-warning">Verrouille</span>
    if (u.must_change_password) return <span className="badge-info">Mot de passe a changer</span>
    return <span className="badge-success">Actif</span>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 flex items-center gap-2">
            <Users className="w-7 h-7 text-blue-500" />
            Comptes de la console
          </h1>
          <p className="text-gray-600 mt-1">Qui peut se connecter, avec quels roles</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => refetch()} className="btn-secondary flex items-center gap-2">
            <RefreshCw className={`w-4 h-4 ${isFetching ? 'animate-spin' : ''}`} />
            Actualiser
          </button>
          <button type="button" aria-haspopup="dialog" onClick={() => { createMutation.reset(); setShowCreate(true) }} className="btn-primary flex items-center gap-2">
            <UserPlus className="w-4 h-4" />
            Nouveau compte
          </button>
        </div>
      </div>

      {notice && !showCreate && (
        <div
          className={`p-4 rounded-lg text-sm flex justify-between items-start gap-4 ${
            notice.kind === 'ok' ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-700'
          }`}
        >
          <span role={notice.kind === 'error' ? 'alert' : 'status'} className="break-all">{notice.text}</span>
          <button onClick={() => setNotice(null)} aria-label="Fermer">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-left text-gray-600">
            <tr>
              <th scope="col" className="px-4 py-3">Compte</th>
              <th scope="col" className="px-4 py-3">Email</th>
              <th scope="col" className="px-4 py-3">Roles</th>
              <th scope="col" className="px-4 py-3">Etat</th>
              <th scope="col" className="px-4 py-3">Derniere connexion</th>
              <th scope="col" className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {users.map((u) => (
              <tr key={u.id} className={u.is_active ? '' : 'opacity-60'}>
                <td className="px-4 py-3">
                  <div className="font-medium">{u.username}</div>
                  <div className="text-xs text-gray-600">{u.full_name || '-'}</div>
                </td>
                <td className="px-4 py-3">{u.email}</td>
                <td className="px-4 py-3">
                  {editing === u.username ? (
                    <RolePicker roles={roles} selected={editRoles} onToggle={(r) => setEditRoles(toggle(editRoles, r))} />
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {u.roles.map((r) => (
                        <span key={r} className={`px-2 py-1 rounded text-xs ${ROLE_COLORS[r] || 'bg-gray-100'}`}>
                          {roleName(r)}
                        </span>
                      ))}
                    </div>
                  )}
                </td>
                <td className="px-4 py-3">{status(u)}</td>
                <td className="px-4 py-3 text-gray-600">
                  {u.last_login ? new Date(u.last_login).toLocaleString('fr-FR') : 'Jamais'}
                </td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-1">
                    {editing === u.username ? (
                      <>
                        <button
                          className="p-2 text-green-800 hover:bg-green-50 rounded"
                          title="Enregistrer" aria-label="Enregistrer"
                          onClick={() => rolesMutation.mutate({ username: u.username, roles: editRoles })}
                        >
                          <Save className="w-4 h-4" />
                        </button>
                        <button className="p-2 text-gray-600 hover:bg-gray-100 rounded" title="Annuler" aria-label="Annuler" onClick={() => setEditing(null)}>
                          <X className="w-4 h-4" />
                        </button>
                      </>
                    ) : (
                      u.is_active && (
                        <>
                          <button
                            className="p-2 text-blue-600 hover:bg-blue-50 rounded"
                            title="Modifier les roles" aria-label="Modifier les roles"
                            onClick={() => {
                              setEditing(u.username)
                              setEditRoles(u.roles)
                            }}
                          >
                            <Edit2 className="w-4 h-4" />
                          </button>
                          <button
                            className="p-2 text-amber-800 hover:bg-amber-50 rounded"
                            title="Reinitialiser le mot de passe" aria-label="Reinitialiser le mot de passe"
                            onClick={() => confirm(`Reinitialiser le mot de passe de ${u.username} ?`) && resetMutation.mutate(u.username)}
                          >
                            <KeyRound className="w-4 h-4" />
                          </button>
                          <button
                            className="p-2 text-gray-600 hover:bg-gray-100 rounded"
                            title="Fermer toutes ses sessions" aria-label="Fermer toutes ses sessions"
                            onClick={() => revokeMutation.mutate(u.username)}
                          >
                            <LogOut className="w-4 h-4" />
                          </button>
                          {u.username !== me?.username && (
                            <button
                              className="p-2 text-red-700 hover:bg-red-50 rounded"
                              title="Desactiver" aria-label="Desactiver"
                              onClick={() => confirm(`Desactiver le compte ${u.username} ?`) && deactivateMutation.mutate(u.username)}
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
          <Shield className="w-5 h-5 text-blue-600" />
          Matrice des roles
        </h3>
        <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
          {roles.map((role) => (
            <div key={role.name} className="border rounded-lg p-4">
              <div className="flex items-center justify-between mb-2">
                <span className={`px-2 py-1 rounded text-xs font-medium ${ROLE_COLORS[role.name] || 'bg-gray-100'}`}>
                  {role.display_name}
                </span>
                {role.level > 0 && <span className="text-xs text-gray-600">Approbation niveau {role.level}</span>}
              </div>
              <p className="text-sm text-gray-600 mb-2">{role.description}</p>
              <p className="text-xs text-gray-600">{role.permissions.join(' · ')}</p>
            </div>
          ))}
        </div>
      </div>

      {showCreate && (
        <Modal titleId="new-console-user-title" onClose={() => setShowCreate(false)}
          className="w-[calc(100%_-_2rem)] max-w-md rounded-xl shadow-xl overflow-y-auto">
          <form
            className="p-6 space-y-4" aria-busy={createMutation.isPending}
            onSubmit={(e) => {
              e.preventDefault()
              createMutation.mutate(newUser)
            }}
          >
            <h2 id="new-console-user-title" data-dialog-title tabIndex={-1} className="text-lg font-semibold">Nouveau compte</h2>
            {createMutation.isError && <p role="alert" className="text-sm text-red-700">{errorMessage(createMutation.error)}</p>}
            <input className="input" placeholder="Nom d'utilisateur" required aria-label="Nom d'utilisateur" value={newUser.username}
              onChange={(e) => setNewUser({ ...newUser, username: e.target.value })} />
            <input className="input" placeholder="Nom complet" aria-label="Nom complet" value={newUser.full_name}
              onChange={(e) => setNewUser({ ...newUser, full_name: e.target.value })} />
            <input className="input" type="email" placeholder="Email" required aria-label="Email" value={newUser.email}
              onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} />
            <input className="input" type="password" autoComplete="new-password" placeholder="Mot de passe provisoire (12 caracteres, lettres et chiffres)"
              required minLength={12} aria-label="Mot de passe provisoire" value={newUser.password}
              onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} />
            <div>
              <p className="text-sm text-gray-600 mb-2">Roles</p>
              <RolePicker roles={roles} selected={newUser.roles}
                onToggle={(r) => setNewUser({ ...newUser, roles: toggle(newUser.roles, r) })} />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => setShowCreate(false)}>Annuler</button>
              <button type="submit" className="btn-primary" disabled={newUser.roles.length === 0 || createMutation.isPending}>
                Creer
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
