/**
 * ChangePassword.tsx - Remplacement du mot de passe provisoire.
 *
 * Affiche a la premiere connexion (compte cree par un admin ou premier admin).
 * Apres le changement, la session est fermee : on se reconnecte avec le
 * nouveau mot de passe.
 */
import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { KeyRound } from 'lucide-react'
import { changePassword } from '../lib/api'
import { useAuthStore } from '../store/auth'

export default function ChangePassword() {
  const { t } = useTranslation()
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
      setError(t('pages.changePassword.mismatch'))
      return
    }
    setLoading(true)
    try {
      await changePassword(current, next)
      logout()
      navigate('/login')
    } catch (err: any) {
      const detail = err.response?.data?.detail
      setError(typeof detail === 'string' ? detail : t('pages.changePassword.failure'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-600 to-blue-800">
      <div className="w-full max-w-md bg-white dark:bg-gray-900 rounded-2xl shadow-2xl p-8">
        <div className="text-center mb-6">
          <div className="w-16 h-16 bg-blue-100 dark:bg-blue-900/40 rounded-full flex items-center justify-center mx-auto mb-4">
            <KeyRound className="w-8 h-8 text-blue-600 dark:text-blue-400" />
          </div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-gray-100">{t('pages.changePassword.title')}</h1>
          <p className="text-gray-500 dark:text-gray-400 mt-2">
            {user?.must_change_password
              ? t('pages.changePassword.temporary')
              : t('pages.changePassword.description')}
          </p>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          {error && <div className="bg-red-50 dark:bg-red-900/40 text-red-600 dark:text-red-400 p-4 rounded-lg text-sm">{error}</div>}
          <input className="input" type="password" placeholder={t('pages.changePassword.current')} required
            value={current} onChange={(e) => setCurrent(e.target.value)} />
          <input className="input" type="password" placeholder={t('pages.changePassword.title')} required minLength={12}
            value={next} onChange={(e) => setNext(e.target.value)} />
          <input className="input" type="password" placeholder={t('pages.changePassword.confirm')} required minLength={12}
            value={confirmation} onChange={(e) => setConfirmation(e.target.value)} />
          <p className="text-xs text-gray-500 dark:text-gray-400">{t('pages.changePassword.policy')}</p>
          <button type="submit" disabled={loading} className="w-full btn-primary py-3 disabled:opacity-50">
            {loading ? t('pages.changePassword.submitting') : t('pages.changePassword.submit')}
          </button>
        </form>
      </div>
    </div>
  )
}
