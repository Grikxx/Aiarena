import { History, LogOut, Shield, Trophy } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Editor } from './Editor'
import { MatchView } from './MatchView'
import { HistoryView, Leaderboard } from './Results'
import type { Account } from './types'
import { Brand } from './ui'
import './workspace.css'

const links = [
  ['arena', 'Arena', Shield],
  ['replays', 'Replays', History],
  ['leaderboard', 'Leaderboard', Trophy],
] as const

export function Workspace({ user, logout }: { user: Account; logout: () => void }) {
  const [path, setPath] = useState(location.hash.slice(1) || 'arena')
  useEffect(() => {
    function change() {
      setPath(location.hash.slice(1) || 'arena')
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  const [view, id] = path.split('/')
  const active = view === 'match' ? 'replays' : view
  return (
    <>
      <header className="app-nav">
        <div className="nav-inner">
          <a href="#arena" aria-label="Parapet home">
            <Brand />
          </a>
          <nav aria-label="Main">
            {links.map(([key, label, Icon]) => (
              <a key={key} href={'#' + key} aria-current={key === active ? 'page' : undefined}>
                <Icon />
                {label}
              </a>
            ))}
          </nav>
          <div className="nav-account">
            <span className="avatar" aria-hidden="true">
              {user.username[0]}
            </span>
            <span className="user-name">{user.username}</span>
            <button className="icon-button" aria-label="Sign out" title="Sign out" onClick={logout}>
              <LogOut />
            </button>
          </div>
        </div>
      </header>
      <main key={path} className="shell">
        {view === 'leaderboard' ? (
          <Leaderboard />
        ) : view === 'replays' ? (
          <HistoryView />
        ) : view === 'match' && id && /^[a-f0-9-]{36}$/.test(id) ? (
          <MatchView id={id} />
        ) : (
          <Editor selected={id} />
        )}
      </main>
    </>
  )
}
