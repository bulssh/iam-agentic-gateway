/**
 * Login.tsx - Page d'authentification de la Gateway IAM.
 *
 * Formulaire username/password qui appelle POST /api/v1/admin/token, puis
 * GET /admin/me pour connaitre les roles et permissions du compte.
 * Premier login (mot de passe provisoire) : redirection vers /change-password.
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/auth'
import { getMe, login } from '../lib/api'
import { Lock, User } from 'lucide-react'

export default function Login() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const navigate = useNavigate()
  const authLogin = useAuthStore((state) => state.login)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)

    try {
      const data = await login(username, password)
      // Le jeton doit etre en place avant l'appel a /me (intercepteur axios).
      authLogin(data.access_token, { username, roles: [], permissions: [], must_change_password: data.must_change_password })
      const me = await getMe()
      authLogin(data.access_token, me)
      navigate(me.must_change_password ? '/change-password' : '/dashboard')
    } catch (err: any) {
      setError(err.response?.data?.detail || 'Erreur de connexion')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-gradient-to-br from-blue-600 to-blue-800">
      <div className="w-full max-w-md">
        <div className="bg-white rounded-2xl shadow-2xl p-8">
          <div className="text-center mb-8">
            <div className="w-16 h-16 bg-blue-100 rounded-full flex items-center justify-center mx-auto mb-4">
              <Lock className="w-8 h-8 text-blue-600" />
            </div>
            <h1 className="text-2xl font-bold text-gray-900">Gateway IAM</h1>
            <p className="text-gray-600 mt-2">Connectez-vous pour continuer</p>
          </div>

          <form aria-busy={loading} onSubmit={handleSubmit} className="space-y-6">
            {error && (
              <div id="password-error" role="alert" className="bg-red-50 text-red-700 p-4 rounded-lg text-sm">
                {error}
              </div>
            )}

            <div>
              <label htmlFor="login-username" className="block text-sm font-medium text-gray-700 mb-2">
                Nom d'utilisateur
              </label>
              <div className="relative">
                <User className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-600" />
                <input
                  id="login-username"
                  name="username"
                  autoComplete="username"
                  aria-invalid={!!error}
                  aria-describedby={error ? "password-error" : undefined}
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="input pl-10"
                  placeholder="admin"
                  required
                />
              </div>
            </div>

            <div>
              <label htmlFor="login-password" className="block text-sm font-medium text-gray-700 mb-2">
                Mot de passe
              </label>
              <div className="relative">
                <Lock className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 text-gray-600" />
                <input
                  id="login-password"
                  name="current-password"
                  autoComplete="current-password"
                  aria-invalid={!!error}
                  aria-describedby={error ? "password-error" : undefined}
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="input pl-10"
                  placeholder="********"
                  required
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full btn-primary py-3 text-lg font-medium disabled:opacity-50"
            >
              {loading ? 'Connexion...' : 'Se connecter'}
            </button>
          </form>

          <div className="mt-6 text-center text-sm text-gray-600">
            <p>Premiere installation : compte admin, mot de passe initial dans les logs de la gateway.</p>
          </div>
        </div>
      </div>
    </main>
  )
}
