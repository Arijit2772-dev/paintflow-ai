import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { login } from '../../api/auth'

// Public demo accounts (also listed in the README). Visitors can't change these passwords.
const DEMO_ACCOUNTS = [
  { role: 'Admin', email: 'admin@paintflow.ai', password: 'admin123',
    note: 'Control tower, forecasts, transfers and the AI operations copilot' },
  { role: 'Dealer', email: 'dealer1@paintflow.ai', password: 'dealer123', note: 'Orders, stock and fulfilment' },
  { role: 'Customer', email: 'rahul@example.com', password: 'customer123', note: 'Shade discovery and orders' },
]

export default function LoginPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const { loginUser, user, loading: authLoading } = useAuth()
  const navigate = useNavigate()

  useEffect(() => {
    if (authLoading || !user) return
    const redirects = { admin: '/admin', dealer: '/dealer', customer: '/customer' }
    navigate(redirects[user.role] || '/customer', { replace: true })
  }, [user, authLoading, navigate])

  const signIn = async (creds) => {
    setError('')
    setLoading(true)

    try {
      const res = await login(creds)
      loginUser(res.data)
      const role = res.data.user.role
      const redirects = { admin: '/admin', dealer: '/dealer', customer: '/customer' }
      navigate(redirects[role] || '/')
    } catch (err) {
      setError(err.response?.data?.detail || 'Login failed. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    signIn({ email, password })
  }

  return (
    <div className="min-h-screen bg-[#fffaf3] flex items-center justify-center px-4 py-10" style={{ fontFamily: '"Space Grotesk", "Poppins", ui-sans-serif, system-ui, sans-serif' }}>
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <Link to="/" className="text-3xl font-bold text-slate-900">
            Paint<span className="text-orange-500">Flow</span>.ai
          </Link>
          <p className="text-slate-500 mt-2">Sign in to your account</p>
        </div>

        <form onSubmit={handleSubmit} className="bg-white rounded-2xl p-8 border border-orange-100 shadow-[0_18px_40px_rgba(249,115,22,0.10)] space-y-5">
          {error && (
            <div role="alert" className="bg-red-50 border border-red-200 rounded-lg px-4 py-3 text-sm text-red-700">
              {error}
            </div>
          )}

          <div>
            <label htmlFor="login-email" className="block text-sm text-slate-600 mb-1.5">Email</label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={e => setEmail(e.target.value)}
              required
              className="w-full px-4 py-2.5 bg-white border border-slate-200 rounded-lg text-slate-900 placeholder-slate-400 focus:outline-none focus:border-orange-400 focus:ring-2 focus:ring-orange-100 transition-colors"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-sm text-slate-600 mb-1.5">Password</label>
            <input
              id="login-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              required
              className="w-full px-4 py-2.5 bg-white border border-slate-200 rounded-lg text-slate-900 placeholder-slate-400 focus:outline-none focus:border-orange-400 focus:ring-2 focus:ring-orange-100 transition-colors"
              placeholder="Enter your password"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 bg-gradient-to-r from-[#f97316] to-[#fb923c] hover:brightness-105 disabled:opacity-50 disabled:cursor-not-allowed text-white rounded-lg font-semibold shadow-[0_10px_24px_rgba(249,115,22,0.3)] transition"
          >
            {loading ? 'Signing in...' : 'Sign In'}
          </button>

          <p className="text-center text-sm text-slate-500">
            Don't have an account?{' '}
            <Link to="/register" className="text-orange-600 hover:text-orange-700 font-medium">
              Register
            </Link>
          </p>

        </form>

        <section aria-labelledby="demo-heading" className="mt-6 bg-white rounded-2xl p-6 border border-orange-100 shadow-[0_18px_40px_rgba(249,115,22,0.10)]">
          <h2 id="demo-heading" className="text-sm font-semibold text-slate-900">Try the live demo</h2>
          <p className="text-xs text-slate-500 mt-1 mb-4">One click signs you in to a demo account with sample data.</p>
          <div className="space-y-2">
            {DEMO_ACCOUNTS.map(a => (
              <button
                key={a.role}
                type="button"
                disabled={loading}
                onClick={() => signIn({ email: a.email, password: a.password })}
                className={`w-full text-left px-4 py-3 rounded-lg border transition-colors disabled:opacity-50 ${a.role === 'Admin'
                  ? 'border-orange-300 bg-orange-50 hover:bg-orange-100' : 'border-slate-200 hover:border-orange-200 hover:bg-[#fffaf3]'}`}
              >
                <span className="block text-sm font-semibold text-slate-900">Continue as {a.role}</span>
                <span className="block text-xs text-slate-500 mt-0.5">{a.note}</span>
              </button>
            ))}
          </div>
        </section>
      </div>
    </div>
  )
}
