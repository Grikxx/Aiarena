import { useCallback, useEffect, useRef, useState } from 'react'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api' + path, {
    ...options,
    redirect: 'error',
    headers: { 'Content-Type': 'application/json', 'X-Aiarena-Request': '1', ...options.headers },
  })
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event('session-expired'))
    }
    throw new ApiError(
      response.status,
      body?.detail ?? 'The server could not complete the request.',
    )
  }
  if (body === null)
    throw new ApiError(502, 'The API is unavailable. Check that the server is running.')
  return body as T
}

export function send<T>(path: string, value: unknown, method = 'POST', key?: string) {
  return api<T>(path, {
    method,
    body: JSON.stringify(value),
    headers: key ? { 'Idempotency-Key': key } : {},
  })
}

export function errorText(error: unknown) {
  return error instanceof ApiError
    ? error.message
    : 'Could not reach Aiarena. Check your connection and retry.'
}

export function useResource<T>(path: string | null) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    setError('')
    api<T>(path, { signal: controller.signal })
      .then((value) => {
        if (!controller.signal.aborted) setData(value)
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorText(e))
      })
    return () => controller.abort()
  }, [path, revision])
  const retry = useCallback(() => setRevision((n) => n + 1), [])
  return { data, error, retry }
}

export function useMatchRequest(destination = 'match') {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const key = useRef<{ value: string; id: string } | null>(null)
  async function run(url: string, data: object) {
    if (pending) return
    setPending(true)
    setError('')
    const value = JSON.stringify([url, data])
    if (value !== key.current?.value) key.current = { value, id: crypto.randomUUID() }
    try {
      const result = await send<{ id: string }>(url, data, 'POST', key.current.id)
      key.current = null
      location.hash = destination + '/' + result.id
    } catch (e) {
      setError(errorText(e))
    } finally {
      setPending(false)
    }
  }
  return { pending, error, run }
}
