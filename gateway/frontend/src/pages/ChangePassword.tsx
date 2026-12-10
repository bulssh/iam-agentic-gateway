/**
 * ChangePassword.tsx - Remplacement du mot de passe provisoire.
 *
 * Affiche a la premiere connexion (compte cree par un admin ou premier admin).
 * Apres le changement, la session est fermee : on se reconnecte avec le
 * nouveau mot de passe.
 */
import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { KeyRound } from 'lucide-react'
import { changePassword } from '../lib/api'
import { useAuthStore } from '../store/auth'

export default function ChangePassword() {
  const navigate = useNavigate()
  const { isAuthenticated, user, logout } = useAuthStore()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (!isAuthenticated) return <Navigate to="/login" />

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    if (next !== confirmation) {
      setError('Les deux saisies du nouveau mot de passe different')
      return
    }
    setLoading(true)
    try {
      await changePassword(current, next)
      logout()
      navigate('/login')
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setError(typeof detail === 'string' ? detail : 'Changement refuse')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-600 to-blue-800">
      <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl p-8">
        <div className="text-center mb-6">
          <div className="w-16 h-16 bg-blue-100 rounded-full flex items-center justify-center mx-auto mb-4">
            <KeyRound className="w-8 h-8 text-blue-600" />
          </div>
          <h1 className="text-2xl font-bold text-gray-900">Nouveau mot de passe</h1>
          <p className="text-gray-600 mt-2">
            {user?.must_change_password
              ? 'Votre mot de passe est provisoire : choisissez-en un nouveau pour continuer.'
              : 'Changez le mot de passe de votre compte.'}
          </p>
        </div>
        <form aria-busy={loading} onSubmit={handleSubmit} className="space-y-4">
          {error && <div id="password-error" role="alert" className="bg-red-50 text-red-700 p-4 rounded-lg text-sm">{error}</div>}
          <label htmlFor="current-password" className="block text-sm font-medium">Mot de passe actuel</label>
          <input className="input" type="password" id="current-password" autoComplete="current-password" required
            value={current} onChange={(e) => setCurrent(e.target.value)} />
          <label htmlFor="new-password" className="block text-sm font-medium">Nouveau mot de passe</label>
          <input className="input" type="password" id="new-password" autoComplete="new-password" aria-describedby="password-policy" required minLength={12}
            value={next} onChange={(e) => setNext(e.target.value)} />
          <label htmlFor="confirm-password" className="block text-sm font-medium">Confirmer le nouveau mot de passe</label>
          <input className="input" type="password" id="confirm-password" autoComplete="new-password" aria-describedby="password-policy" required minLength={12}
            value={confirmation} onChange={(e) => setConfirmation(e.target.value)} />
          <p id="password-policy" className="text-xs text-gray-600">12 caracteres minimum, avec au moins une lettre et un chiffre.</p>
          <button type="submit" disabled={loading} className="w-full btn-primary py-3 disabled:opacity-50">
            {loading ? 'Enregistrement...' : 'Changer le mot de passe'}
          </button>
        </form>
      </div>
    </main>
  )
}
