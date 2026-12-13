import { useCallback, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowRightIcon, ArrowsRightLeftIcon, BuildingOffice2Icon, ChartBarIcon, ChatBubbleLeftRightIcon,
  CloudIcon, ShieldCheckIcon, ShoppingBagIcon, SparklesIcon, TruckIcon, UserGroupIcon,
} from '@heroicons/react/24/outline'
import { useAuth } from '../contexts/AuthContext'
import RollerIntro from '../components/intro/RollerIntro'

const GITHUB_URL = 'https://github.com/Arijit2772-dev/paintflow-ai'

// Real shades from the catalogue (seed/paint_catalog.py).
const SWATCHES = [
  ['Bridal Red', '#C41E3A'], ['Terracotta Dream', '#E2725B'], ['Coral Sunset', '#FF7F50'],
  ['Sunrise Yellow', '#FFD700'], ['Emerald Isle', '#50C878'], ['Forest Canopy', '#228B22'],
  ['Pacific Breeze', '#4F97A3'], ['Cobalt Dream', '#0047AB'], ['Warm Blush', '#DE5D83'],
]

const PORTALS = [
  {
    role: 'Admin', icon: BuildingOffice2Icon, tint: 'from-orange-500 to-amber-400',
    text: 'Control tower for the manufacturer: stock across 10 warehouses, demand forecasts, dead stock, transfers and the AI copilot.',
  },
  {
    role: 'Dealer', icon: UserGroupIcon, tint: 'from-emerald-500 to-teal-400',
    text: 'Workspace for paint dealers: place orders, track stock and deliveries, and handle customer requests.',
  },
  {
    role: 'Customer', icon: ShoppingBagIcon, tint: 'from-rose-500 to-pink-400',
    text: 'Find a shade by colour, photo or nearby dealer, save a wishlist and order through a dealer.',
  },
]

const FEATURES = [
  { icon: ChatBubbleLeftRightIcon, title: 'AI operations copilot',
    text: 'Ask in plain English. An LLM agent calls read-only tools over live inventory, shows every tool call, and suggests transfers it has checked.' },
  { icon: ChartBarIcon, title: 'Demand forecasts',
    text: 'Prophet forecasts per shade, pack size and region, built from two years of sales history.' },
  { icon: ArrowsRightLeftIcon, title: 'Stock transfers',
    text: 'Recommended moves between warehouses, checked against reorder points and stock already in transit.' },
  { icon: CloudIcon, title: 'Scenario simulations',
    text: 'See how a truck strike, a heatwave or an early monsoon would shift demand and stock risk.' },
  { icon: ShieldCheckIcon, title: 'Role-based access',
    text: 'One login with JWT auth; each role only reaches its own portal and API routes.' },
  { icon: TruckIcon, title: 'Deployed and tested',
    text: 'React, FastAPI and PostgreSQL in Docker on Azure, with HTTPS and GitHub Actions CI on every push.' },
]

const fontStyle = { fontFamily: '"Space Grotesk", "Poppins", ui-sans-serif, system-ui, sans-serif' }

function CopilotPreview() {
  return (
    <div className="relative">
      <div className="absolute -inset-4 rounded-[2rem] bg-gradient-to-br from-orange-300/50 via-amber-200/40 to-rose-200/40 blur-2xl" aria-hidden="true" />
      <figure className="relative">
        <div className="rounded-3xl bg-white border border-orange-100 shadow-[0_24px_60px_rgba(249,115,22,0.18)] overflow-hidden">
          <div className="flex items-center gap-2 px-5 py-3 bg-gradient-to-r from-[#f97316] via-[#ff8f1f] to-[#ffb114] text-white">
            <SparklesIcon className="w-4 h-4" />
            <span className="text-sm font-semibold">Operations Copilot</span>
          </div>
          <div className="p-5 space-y-4 text-sm">
            <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-orange-500 text-white px-4 py-2">
              Why is Bridal Red low in Pune?
            </p>
            <p className="max-w-[92%] rounded-2xl rounded-bl-md bg-orange-50 text-slate-700 px-4 py-3 leading-relaxed">
              Pune has 20 units of Bridal Red 1L left, about 0.6 days of cover. Mumbai can spare stock above its
              reorder point. Moving 980 units brings Pune to 30 days of cover.
            </p>
            <div className="rounded-2xl border border-orange-100 bg-[#fffaf3] p-4">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-orange-600">Checked transfer</p>
              <div className="mt-2 flex items-center justify-between gap-3">
                <div>
                  <p className="font-semibold text-slate-900">Mumbai</p>
                  <p className="text-xs text-slate-500">3,200 → 2,220 units</p>
                </div>
                <div className="flex-1 border-t-2 border-dashed border-orange-300 relative">
                  <span className="absolute left-1/2 -translate-x-1/2 -top-3 whitespace-nowrap rounded-full bg-orange-500 text-white text-[11px] font-semibold px-2 py-0.5">
                    980 units
                  </span>
                </div>
                <div className="text-right">
                  <p className="font-semibold text-slate-900">Pune</p>
                  <p className="text-xs text-slate-500">0.6 → 30 days cover</p>
                </div>
              </div>
            </div>
            <p className="text-xs text-slate-400">Checked live data with 3 tool calls</p>
          </div>
        </div>
        <figcaption className="mt-3 text-center text-xs text-slate-500">An answer from the live demo&apos;s sample data</figcaption>
      </figure>
    </div>
  )
}

export default function LandingPage() {
  const { isAuthenticated, user } = useAuth()
  const [showIntro, setShowIntro] = useState(() => {
    try {
      return window.sessionStorage.getItem('pf_intro_seen') !== '1'
    } catch {
      return true
    }
  })

  const handleIntroComplete = useCallback(() => {
    try {
      window.sessionStorage.setItem('pf_intro_seen', '1')
    } catch {
      // Ignore storage errors and proceed with normal UI flow.
    }
    setShowIntro(false)
  }, [])

  const primaryTo = isAuthenticated ? '/app' : '/login'
  const primaryLabel = isAuthenticated ? `Continue as ${user?.role || 'user'}` : 'Try the live demo'

  return (
    <>
      {showIntro ? (
        <>
          <RollerIntro onComplete={handleIntroComplete} />
          <button
            type="button"
            onClick={handleIntroComplete}
            className="fixed bottom-6 right-6 z-[150] rounded-full bg-white/90 px-4 py-2 text-sm font-medium text-slate-800 shadow-lg hover:bg-white"
          >
            Skip intro
          </button>
        </>
      ) : null}

      <div
        className={`min-h-screen bg-[#fffaf3] text-slate-900 transition-opacity duration-700 ${showIntro ? 'opacity-0' : 'opacity-100'}`}
        style={fontStyle}
      >
        <header className="bg-gradient-to-r from-[#f97316] via-[#ff8f1f] to-[#ffb114] text-white shadow-[0_14px_35px_rgba(249,115,22,0.35)]">
          <div className="max-w-6xl mx-auto px-5 md:px-6 py-4 flex items-center justify-between gap-4">
            <Link to="/" className="text-xl font-bold tracking-tight">PaintFlow.ai</Link>
            <nav className="flex items-center gap-1 sm:gap-2">
              <a href={GITHUB_URL} target="_blank" rel="noreferrer"
                className="hidden sm:inline-flex px-3 py-2 rounded-lg text-sm text-white/90 hover:bg-white/15">
                GitHub
              </a>
              <Link to="/login" className="px-3 py-2 rounded-lg text-sm text-white/90 hover:bg-white/15">Sign in</Link>
              <Link to="/register"
                className="px-3 sm:px-4 py-2 rounded-lg bg-white text-sm font-semibold text-orange-600 hover:bg-orange-50 shadow-sm">
                Create account
              </Link>
            </nav>
          </div>
        </header>

        <main>
          <section className="max-w-6xl mx-auto px-5 md:px-6 pt-12 md:pt-20 pb-14 grid lg:grid-cols-[1.1fr_1fr] gap-12 items-center">
            <div>
              <span className="inline-flex items-center gap-2 rounded-full border border-orange-200 bg-white px-3 py-1.5 text-xs font-medium text-orange-700">
                <SparklesIcon className="w-4 h-4" /> Supply-chain platform for a paint brand
              </span>
              <h1 className="mt-5 text-4xl md:text-6xl font-bold leading-[1.05] tracking-tight">
                Keep every shade{' '}
                <span className="bg-gradient-to-r from-[#f97316] via-[#e11d48] to-[#7c3aed] bg-clip-text text-transparent">
                  on the shelf
                </span>
                .
              </h1>
              <p className="mt-5 text-lg text-slate-600 max-w-xl leading-relaxed">
                PaintFlow connects a paint manufacturer, its dealers and their customers. It forecasts demand by shade
                and region, moves stock between warehouses before it runs out, and has an AI copilot that answers from
                live inventory.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Link to={primaryTo}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-[#f97316] to-[#fb923c] px-6 py-3 font-semibold text-white shadow-[0_12px_30px_rgba(249,115,22,0.35)] hover:brightness-105">
                  {primaryLabel} <ArrowRightIcon className="w-4 h-4" />
                </Link>
                <a href={GITHUB_URL} target="_blank" rel="noreferrer"
                  className="inline-flex items-center rounded-xl border border-slate-200 bg-white px-6 py-3 font-medium text-slate-700 hover:border-orange-300 hover:text-orange-700">
                  View the code
                </a>
              </div>
              {!isAuthenticated && (
                <p className="mt-3 text-sm text-slate-500">No sign-up needed: pick Admin, Dealer or Customer on the next page.</p>
              )}

              <ul className="mt-10 flex flex-wrap gap-2" aria-label="Sample shades from the catalogue">
                {SWATCHES.map(([name, hex]) => (
                  <li key={name} title={name}
                    className="h-10 w-10 rounded-xl shadow-sm ring-1 ring-black/5 transition-transform hover:-translate-y-1"
                    style={{ backgroundColor: hex }}>
                    <span className="sr-only">{name}</span>
                  </li>
                ))}
              </ul>
            </div>

            <CopilotPreview />
          </section>

          <section className="bg-white border-y border-orange-100">
            <div className="max-w-6xl mx-auto px-5 md:px-6 py-16">
              <h2 className="text-3xl font-bold tracking-tight">Three portals, one login</h2>
              <p className="mt-2 text-slate-600">Each role sees only its own workspace. Try any of them with sample data.</p>
              <div className="mt-8 grid md:grid-cols-3 gap-5">
                {PORTALS.map(({ role, icon: Icon, tint, text }) => (
                  <article key={role}
                    className="group rounded-2xl border border-slate-100 bg-[#fffaf3] p-6 shadow-sm hover:shadow-[0_18px_40px_rgba(249,115,22,0.15)] hover:-translate-y-1 transition-all">
                    <div className={`inline-flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br ${tint} text-white shadow-md`}>
                      <Icon className="w-6 h-6" />
                    </div>
                    <h3 className="mt-4 text-lg font-semibold">{role}</h3>
                    <p className="mt-2 text-sm text-slate-600 leading-relaxed">{text}</p>
                    <Link to="/login" className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-orange-600 group-hover:gap-2 transition-all">
                      Open the {role.toLowerCase()} demo <ArrowRightIcon className="w-4 h-4" />
                    </Link>
                  </article>
                ))}
              </div>
            </div>
          </section>

          <section className="max-w-6xl mx-auto px-5 md:px-6 py-16">
            <h2 className="text-3xl font-bold tracking-tight">What&apos;s inside</h2>
            <div className="mt-8 grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {FEATURES.map(({ icon: Icon, title, text }) => (
                <article key={title} className="rounded-2xl bg-white border border-slate-100 p-6 shadow-sm">
                  <Icon className="w-6 h-6 text-orange-500" />
                  <h3 className="mt-3 font-semibold">{title}</h3>
                  <p className="mt-2 text-sm text-slate-600 leading-relaxed">{text}</p>
                </article>
              ))}
            </div>
          </section>

          <section className="max-w-6xl mx-auto px-5 md:px-6 pb-16">
            <div className="rounded-3xl bg-gradient-to-r from-[#f97316] via-[#ff8f1f] to-[#ffb114] px-8 py-10 text-white flex flex-col md:flex-row md:items-center md:justify-between gap-6 shadow-[0_24px_60px_rgba(249,115,22,0.3)]">
              <div>
                <h2 className="text-2xl md:text-3xl font-bold">See it with real numbers</h2>
                <p className="mt-2 text-white/90">240 SKUs, 10 warehouses, 50 dealers and two years of sales, ready to explore.</p>
              </div>
              <Link to={primaryTo}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-white px-6 py-3 font-semibold text-orange-600 hover:bg-orange-50 shrink-0">
                {primaryLabel} <ArrowRightIcon className="w-4 h-4" />
              </Link>
            </div>
          </section>
        </main>

        <footer className="border-t border-orange-100 py-6 text-center text-sm text-slate-500">
          PaintFlow.ai · demo project with sample data ·{' '}
          <a href={GITHUB_URL} target="_blank" rel="noreferrer" className="text-orange-600 hover:underline">source on GitHub</a>
        </footer>
      </div>
    </>
  )
}
