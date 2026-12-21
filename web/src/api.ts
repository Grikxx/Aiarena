import { useEffect, useState } from 'react'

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

export function useResource<T>(path: string) {
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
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
  return { data, error, retry: () => setRevision((n) => n + 1) }
}
