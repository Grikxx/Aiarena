import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { api, ApiError, errorText, send } from './api'
import type { Account } from './types'
import { Loading, Problem } from './ui'
import { Welcome } from './Welcome'
import { Workspace } from './Workspace'
import './base.css'

function App() {
  const [account, setAccount] = useState<Account | null>()
  const [expired, setExpired] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api<Account>('/auth/me', { signal: controller.signal })
      .then((user) => {
        if (!controller.signal.aborted) setAccount(user)
      })
      .catch((e) => {
        if (controller.signal.aborted) return
        if (e instanceof ApiError && e.status === 401) setAccount(null)
        else setError(errorText(e))
      })
    function expire() {
      setExpired(true)
      setAccount(null)
    }
    window.addEventListener('session-expired', expire)
    return () => {
      controller.abort()
      window.removeEventListener('session-expired', expire)
    }
  }, [])

  async function logout() {
    try {
      await send('/auth/logout', {})
      location.hash = 'arena'
      setExpired(false)
      setAccount(null)
    } catch (e) {
      setError(errorText(e))
    }
  }

  if (error)
    return (
      <main className="shell">
        <Problem message={error} retry={() => location.reload()} />
      </main>
    )
  if (account === undefined) return <Loading>Opening Parapet…</Loading>
  if (!account) return <Welcome expired={expired} onLogin={setAccount} />
  return <Workspace user={account} logout={logout} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
