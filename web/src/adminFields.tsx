import { useState } from 'react'
import { ApiError, errorText, send } from './api'
import { Problem } from './ui'

export function units(value: string, digits: number) {
  const [whole = '', fraction = ''] = value.trim().split('.')
  if (!/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.trim()) || fraction.length > digits) return NaN
  return Number(whole + fraction.padEnd(digits, '0'))
}

export function MoneyField({
  label,
  initial,
  rate,
  name,
}: {
  name: string
  label: string
  initial: number | undefined
  rate?: boolean
}) {
  const scale = rate ? 1_000 : 1_000_000
  return (
    <label className="field">
      {label}
      <span className="money-field">
        <span aria-hidden="true">$</span>
        <input
          name={name}
          type="text"
          autoComplete="off"
          inputMode="decimal"
          required
          defaultValue={initial === undefined ? '' : initial / scale}
          placeholder={rate ? '0.000' : '0.00'}
          maxLength={16}
        />
      </span>
    </label>
  )
}

export function useAdminSave(refresh: () => void) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState(false)

  function clear() {
    setNotice('')
    setError('')
    setConflict(false)
  }

  async function save(path: string, value: unknown, success: string, method = 'PUT') {
    if (pending) return
    clear()
    setPending(true)
    try {
      await send('/admin' + path, value, method)
      setNotice(success)
      refresh()
    } catch (e) {
      setConflict(e instanceof ApiError && e.status === 409)
      setError(errorText(e))
    } finally {
      setPending(false)
    }
  }

  const message = error ? (
    <Problem
      message={error}
      retry={
        conflict
          ? () => {
              clear()
              refresh()
            }
          : undefined
      }
    />
  ) : (
    notice && (
      <p className="save-note" role="status">
        {notice}
      </p>
    )
  )
  return { pending, clear, save, message, setError }
}
