import { Crosshair, History, LogOut, Settings, Shield, Swords, Trophy } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Players } from './Players'
import { Admin } from './Admin'
import { ScreeningLab } from './Screening'
import { Duels } from './Duels'
import { Attack } from './Attack'
import { Editor } from './Editor'
import { MatchView } from './MatchView'
import { HistoryView, Leaderboard } from './Results'
import type { Account } from './types'
import { Brand, Problem } from './ui'
import './workspace.css'

const links = [
  ['arena', 'Defend', Shield],
  ['attack', 'Attack', Crosshair],
  ['duels', '1v1', Swords],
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
          <a href="#arena" aria-label="Aiarena home">
            <Brand />
          </a>
          <nav aria-label="Main" className={user.is_admin ? 'admin-nav' : undefined}>
            {links.map(([key, label, Icon]) => (
              <a key={key} href={'#' + key} aria-current={key === active ? 'page' : undefined}>
                <Icon />
                {label}
              </a>
            ))}
            {user.is_admin && (
              <a href="#admin" aria-current={view === 'admin' ? 'page' : undefined}>
                <Settings /> Admin
              </a>
            )}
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
        {view === 'admin' && !user.is_admin ? (
          <Problem message="Administrator access required. Sign in with an approved account." />
        ) : view === 'admin' ? (
          id === 'players' ? (
            <Players />
          ) : (
            <Admin />
          )
        ) : view === 'duels' ? (
          <Duels selected={id} />
        ) : view === 'attack' ? (
          <Attack selected={id} />
        ) : view === 'lab' ? (
          <ScreeningLab />
        ) : view === 'leaderboard' ? (
          <Leaderboard />
        ) : view === 'replays' ? (
          <HistoryView />
        ) : view === 'match' && id && /^[a-f0-9-]{36}$/.test(id) ? (
          <MatchView id={id} />
        ) : (
          <Editor selected={id} admin={user.is_admin} />
        )}
      </main>
    </>
  )
}
