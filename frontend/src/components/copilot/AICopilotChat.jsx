import { useState, useRef, useEffect } from 'react'
import { createPortal } from 'react-dom'
import { ChatBubbleLeftRightIcon, XMarkIcon, PaperAirplaneIcon } from '@heroicons/react/24/solid'
import { sendChat, fetchCopilotStatus } from '../../api/copilot'
import ChatBubble from './ChatBubble'

const SUGGESTIONS = ['Why is Bridal Red low in Pune?', 'Stockouts in the South', 'Overstock in North', 'Open transfers']
const MAX_HISTORY = 10

export default function AICopilotChat() {
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState(null)   // 'ai' | 'offline'
  const [provider, setProvider] = useState(null)   // 'anthropic' | 'groq' | null
  const [messages, setMessages] = useState([
    { text: 'Ask me about stock, stockouts, overstock, demand trends, transfers or dealers. '
          + 'Every number comes from the live database.', isUser: false, greeting: true },
  ])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef(null)

  useEffect(() => {
    if (open && mode === null) {
      fetchCopilotStatus()
        .then(r => { setMode(r.data.mode); setProvider(r.data.provider || null) })
        .catch(() => setMode('offline'))
    }
  }, [open, mode])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  const send = async (text) => {
    const userMsg = (text ?? input).trim()
    if (!userMsg || loading) return
    setInput('')
    const history = messages
      .filter(m => !m.greeting && !m.error)
      .slice(-MAX_HISTORY)
      .map(m => ({ role: m.isUser ? 'user' : 'assistant', text: m.text.slice(0, 4000) }))
    setMessages(prev => [...prev, { text: userMsg, isUser: true }])
    setLoading(true)

    try {
      const res = await sendChat(userMsg, history)
      setMessages(prev => [...prev, { ...res.data, isUser: false }])
    } catch (err) {
      const detail = err.response?.data?.detail
      const text = typeof detail === 'string' ? detail
        : err.code === 'ECONNABORTED' ? 'That took too long. Try a narrower question.'
        : 'Something went wrong. Try again.'
      setMessages(prev => [...prev, { text, isUser: false, error: true }])
    } finally {
      setLoading(false)
    }
  }

  // Portal to <body>: an animated (transformed) parent would otherwise pin this "fixed" widget to the page.
  if (!open) {
    return createPortal(
      <button
        onClick={() => setOpen(true)}
        aria-label="Open AI copilot"
        className="fixed bottom-6 right-6 z-50 h-12 pl-4 pr-5 rounded-full bg-blue-600 hover:bg-blue-500 text-white text-sm font-medium shadow-2xl flex items-center gap-2 transition-transform hover:scale-105"
      >
        <ChatBubbleLeftRightIcon className="w-5 h-5" />
        Ask AI copilot
      </button>,
      document.body,
    )
  }

  return createPortal(
    <div className="fixed bottom-6 right-6 z-50 w-[26rem] max-w-[calc(100vw-2rem)] h-[560px] max-h-[calc(100vh-3rem)] bg-gray-900 border border-gray-700 rounded-2xl shadow-2xl flex flex-col overflow-hidden">
      <div className="flex items-center justify-between px-4 py-3 bg-blue-600/20 border-b border-gray-800">
        <div className="flex items-center gap-2">
          <div className={`w-2 h-2 rounded-full ${mode === 'ai' ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'}`} />
          <span className="text-sm font-semibold text-white">Operations Copilot</span>
          {mode && (
            <span
              title={mode !== 'ai' ? 'No AI key on the server: keyword router over the same live-data tools'
                : provider === 'groq' ? 'An open model on Groq\'s free tier picks tools and reasons over live data'
                  : 'Claude picks tools and reasons over live data'}
              className={`text-[10px] px-1.5 py-0.5 rounded ${mode === 'ai'
                ? 'bg-emerald-500/20 text-emerald-300' : 'bg-amber-500/20 text-amber-300'}`}
            >
              {mode !== 'ai' ? 'Offline mode' : provider === 'groq' ? 'AI · Groq' : 'Claude'}
            </span>
          )}
        </div>
        <button onClick={() => setOpen(false)} aria-label="Close copilot" className="text-gray-400 hover:text-white">
          <XMarkIcon className="w-5 h-5" />
        </button>
      </div>

      <div className="flex-1 overflow-auto p-4 space-y-1">
        {messages.map((msg, i) => (
          <ChatBubble key={i} message={msg} isUser={msg.isUser} />
        ))}
        {loading && (
          <div className="flex justify-start mb-3">
            <div className="bg-gray-800 rounded-2xl rounded-bl-sm px-4 py-2 text-xs text-gray-400 flex items-center gap-2">
              <span className="flex gap-1">
                <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
                <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
                <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
              </span>
              Checking live data…
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="border-t border-gray-800 p-3">
        <form className="flex gap-2" onSubmit={e => { e.preventDefault(); send() }}>
          <input
            value={input}
            onChange={e => setInput(e.target.value)}
            maxLength={1000}
            placeholder="Ask about stock, demand, transfers…"
            aria-label="Message the copilot"
            className="flex-1 bg-gray-800 text-white text-sm rounded-lg px-3 py-2 outline-none focus:ring-1 focus:ring-blue-500 placeholder-gray-600"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            aria-label="Send"
            className="p-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 rounded-lg transition-colors"
          >
            <PaperAirplaneIcon className="w-4 h-4 text-white" />
          </button>
        </form>
        <div className="flex flex-wrap gap-1.5 mt-2">
          {SUGGESTIONS.map(q => (
            <button
              key={q}
              onClick={() => send(q)}
              disabled={loading}
              className="text-[10px] text-gray-400 bg-gray-800 px-2 py-1 rounded-full hover:bg-gray-700 hover:text-gray-200 transition-colors disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  )
}
