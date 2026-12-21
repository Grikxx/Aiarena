import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'

function App() {
  const [status, setStatus] = useState('Checking connection…')

  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/health', { signal: controller.signal })
      .then(response => setStatus(response.ok ? 'Arena ready' : 'Waiting for the database'))
      .catch(() => {
        if (!controller.signal.aborted) setStatus('Server unreachable')
      })
    return () => controller.abort()
  }, [])

  return <main><h1>Parapet</h1><p role="status">{status}</p></main>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
