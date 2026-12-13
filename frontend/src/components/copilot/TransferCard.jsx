import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRightIcon, TruckIcon } from '@heroicons/react/24/solid'
import { createTransfer } from '../../api/admin'

const days = (d) => (d == null ? 'n/a' : `${d} d`)

export default function TransferCard({ props }) {
  const { sku_id, sku_code, shade, size, quantity, reason, from, to } = props || {}
  const [state, setState] = useState({ status: 'idle' })   // idle | saving | created | error

  const handleCreate = async () => {
    setState({ status: 'saving' })
    try {
      const res = await createTransfer({
        from_warehouse_id: from.id,
        to_warehouse_id: to.id,
        sku_id,
        quantity,
        reason: (reason || `Copilot: restore ${shade} ${size} cover in ${to.city}`).slice(0, 255),
      })
      setState({ status: 'created', id: res.data.transfer_id })
    } catch (err) {
      setState({ status: 'error', message: err.response?.data?.detail || 'Could not create the transfer.' })
    }
  }

  return (
    <div className="bg-gray-800/80 rounded-lg p-4 border border-gray-700 mt-2" data-testid="transfer-card">
      <div className="flex items-center gap-2 text-xs text-gray-400 mb-3">
        <TruckIcon className="w-4 h-4" />
        <span>Suggested transfer (validated against live stock)</span>
      </div>

      <div className="flex items-center justify-between mb-3">
        <div className="text-center">
          <p className="text-sm font-semibold text-white">{from?.city}</p>
          <p className="text-[10px] text-gray-500">{from?.stock_before} → {from?.stock_after} units</p>
        </div>
        <div className="flex items-center gap-1 text-yellow-400">
          <div className="h-px w-6 bg-yellow-400/50" />
          <ArrowRightIcon className="w-4 h-4" />
          <div className="h-px w-6 bg-yellow-400/50" />
        </div>
        <div className="text-center">
          <p className="text-sm font-semibold text-white">{to?.city}</p>
          <p className="text-[10px] text-gray-500">{to?.stock_before} → {to?.stock_after} units</p>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-2 text-xs mb-3">
        <div>
          <span className="text-gray-500">SKU</span>
          <p className="text-white font-medium">{shade} {size}</p>
          <p className="text-[10px] text-gray-500 font-mono">{sku_code}</p>
        </div>
        <div>
          <span className="text-gray-500">Quantity</span>
          <p className="text-white font-medium">{quantity?.toLocaleString('en-IN')} units</p>
        </div>
        <div>
          <span className="text-gray-500">{to?.city} cover</span>
          <p className="text-white font-medium">{days(to?.cover_before)} → {days(to?.cover_after_incl_inbound ?? to?.cover_after)}</p>
        </div>
      </div>
      {to?.already_inbound_units > 0 && (
        <p className="text-[11px] text-gray-400 mb-3">
          Includes {to.already_inbound_units} units already in open transfers to {to.city}.
        </p>
      )}

      {state.status === 'created' ? (
        <p className="text-xs text-emerald-400">
          Transfer #{state.id} created as PENDING.{' '}
          <Link to="/admin/transfers" className="underline hover:text-emerald-300">Review it in Transfers</Link>
        </p>
      ) : (
        <>
          <button
            onClick={handleCreate}
            disabled={state.status === 'saving'}
            className="w-full py-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white text-sm font-medium rounded-lg transition-colors"
          >
            {state.status === 'saving' ? 'Creating…' : 'Create transfer request'}
          </button>
          {state.status === 'error' && <p className="text-xs text-red-400 mt-2">{state.message}</p>}
        </>
      )}
    </div>
  )
}
