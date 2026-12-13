import { useState } from 'react'
import TransferCard from './TransferCard'

const WIDGETS = {
  TRANSFER_CARD: (props) => <TransferCard props={props} />,
}

function ToolTrace({ trace }) {
  const [open, setOpen] = useState(false)
  if (!trace?.length) return null
  return (
    <div className="mt-1 text-[11px] text-gray-500">
      <button onClick={() => setOpen(o => !o)} className="hover:text-gray-300" aria-expanded={open}>
        {open ? '▾' : '▸'} Checked live data with {trace.length} tool call{trace.length > 1 ? 's' : ''}
      </button>
      {open && (
        <ul className="mt-1 space-y-0.5 pl-3 border-l border-gray-700">
          {trace.map((t, i) => (
            <li key={i} className={t.ok ? '' : 'text-amber-500'}>
              <span className="font-mono text-gray-400">{t.tool}</span>
              {Object.keys(t.input || {}).length > 0 && (
                <span className="font-mono"> ({Object.entries(t.input).filter(([, v]) => v != null)
                  .map(([k, v]) => `${k}=${v}`).join(', ')})</span>
              )}
              : {t.summary}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function ChatBubble({ message, isUser }) {
  if (isUser) {
    return (
      <div className="flex justify-end mb-3">
        <div className="bg-blue-600 text-white rounded-2xl rounded-br-sm px-4 py-2 max-w-[80%] text-sm">
          {message.text}
        </div>
      </div>
    )
  }

  return (
    <div className="flex justify-start mb-3">
      <div className="max-w-[92%]">
        {message.notice && <p className="text-[11px] text-amber-400 mb-1">{message.notice}</p>}
        <div className={`rounded-2xl rounded-bl-sm px-4 py-2 text-sm leading-relaxed whitespace-pre-line ${
          message.error ? 'bg-red-900/40 text-red-200' : 'bg-gray-800 text-gray-200'}`}>
          {message.text}
        </div>
        {message.ui_widget && WIDGETS[message.ui_widget.type]?.(message.ui_widget.props)}
        <ToolTrace trace={message.trace} />
      </div>
    </div>
  )
}
