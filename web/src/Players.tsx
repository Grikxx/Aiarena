import {
  ChevronLeft,
  ChevronRight,
  Minus,
  Plus,
  RefreshCcw,
  Settings,
  Users,
  X,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { errorText, send, useResource } from './api'
import { Loading, Problem, dateLabel } from './ui'

type Player = {
  id: string
  username: string
  created_at: string
  is_admin: boolean
  used: number
  plays: number
  last_play: string | null
  remaining: number | null
}
type Directory = {
  day: string
  total: number
  found: number
  daily_quota: number
  players: Player[]
}
type Change = { changed_at: string; admin: string; before_left: number; after_left: number }

function DirectoryView({
  size,
  render,
}: {
  size: number
  render: (data: Directory, reload: () => void) => ReactNode
}) {
  const [offset, setOffset] = useState(0)
  const [query, setQuery] = useState('')
  const [term, setTerm] = useState('')
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setTerm(query)
      setOffset(0)
    }, 220)
    return () => window.clearTimeout(timer)
  }, [query])
  const { data, error, retry } = useResource<Directory>(
    '/admin/players?size=' + size + '&offset=' + offset + '&q=' + encodeURIComponent(term),
  )
  return (
    <div className="directory">
      <div className="row wrap">
        <input
          type="search"
          aria-label="Search registered players"
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.preventDefault()
          }}
          placeholder="Search by username"
          maxLength={28}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="button" className="icon-button" onClick={retry} aria-label="Refresh players">
          <RefreshCcw />
        </button>
      </div>
      {error ? (
        <Problem message={error} retry={retry} />
      ) : !data ? (
        <Loading />
      ) : (
        <>
          <div className="row between wrap directory-count">
            <span>
              {data.found ? offset + 1 : 0}–{Math.min(data.found, offset + size)} of {data.found} ·{' '}
              {data.total} registered
            </span>
            <div className="row">
              <button
                type="button"
                className="icon-button"
                aria-label="Previous players"
                disabled={!offset}
                onClick={() => setOffset(offset - size)}
              >
                <ChevronLeft />
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label="Next players"
                disabled={offset + size >= data.found}
                onClick={() => setOffset(offset + size)}
              >
                <ChevronRight />
              </button>
            </div>
          </div>
          {data.found ? render(data, retry) : <p>No matching players.</p>}
        </>
      )}
    </div>
  )
}

export function SharePlayers({
  names,
  update,
}: {
  names: string[]
  update: (v: string[]) => void
}) {
  const [open, setOpen] = useState(!!names.length)
  function toggle(name: string) {
    update(names.includes(name) ? names.filter((n) => n !== name) : [...names, name])
  }
  return (
    <div className="share-players">
      <button
        className="text-button"
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Users /> Share with specific players {names.length ? '(' + names.length + ')' : ''}
      </button>
      <p className="small">Admins always have access. Leave the list empty for admin-only use.</p>
      {names.length > 0 && (
        <div className="row wrap selected-players">
          {names.map((name) => (
            <button
              key={name}
              type="button"
              className="tag"
              aria-label={'Remove ' + name}
              onClick={() => toggle(name)}
            >
              {name}
              <X />
            </button>
          ))}
        </div>
      )}
      {open && (
        <DirectoryView
          size={6}
          render={({ players }) => (
            <div className="share-grid">
              {players.map((player) => (
                <label key={player.id} className="row">
                  <input
                    type="checkbox"
                    checked={player.is_admin || names.includes(player.username)}
                    disabled={player.is_admin}
                    onChange={() => toggle(player.username)}
                  />
                  <span>
                    {player.username}
                    {player.is_admin && ' · Admin'}
                  </span>
                </label>
              ))}
            </div>
          )}
        />
      )}
    </div>
  )
}

function ChangeHistory({ id }: { id: string }) {
  const { data, error, retry } = useResource<Change[]>('/admin/players/' + id + '/changes')
  if (error) return <Problem message={error} retry={retry} />
  if (!data) return <Loading />
  return data.length ? (
    <ul className="change-list">
      {data.map((c, i) => (
        <li key={i}>
          {dateLabel(c.changed_at)} · {c.admin} changed {c.before_left} → {c.after_left} remaining
        </li>
      ))}
    </ul>
  ) : (
    <p className="small">No manual changes yet.</p>
  )
}

function PlayerRow({ player, day, reload }: { player: Player; day: string; reload: () => void }) {
  const { id, username, remaining } = player
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(String(remaining))
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  useEffect(() => {
    setEditing(false)
    setValue(String(remaining))
    setError('')
  }, [remaining, day])
  async function save(next: number | null) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await send<{ remaining: number }>(
        '/admin/players/' + id + '/attempts',
        { day, expected: remaining, remaining: next },
        'PUT',
      )
      setNotice('Saved · ' + result.remaining + ' attempts left')
      setEditing(false)
      reload()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }
  const count = Number(value)
  return (
    <article className="player-row">
      <div className="player-info">
        <div>
          <strong>{username}</strong>
          {player.is_admin && <span className="tag">Admin</span>}
          <small>Joined {new Date(player.created_at).toLocaleDateString()}</small>
        </div>
        <div>
          {player.plays} total plays
          <small>
            {player.last_play ? 'Last played ' + dateLabel(player.last_play) : 'No plays yet'}
          </small>
        </div>
        <div>
          <strong>{remaining === null ? 'Unlimited' : remaining + ' left'}</strong>
          <small>{player.used} used today</small>
        </div>
        {remaining !== null && (
          <button
            type="button"
            className="secondary"
            aria-expanded={editing}
            aria-label={'Edit attempts for ' + username}
            onClick={() => {
              setEditing(!editing)
              setValue(String(remaining))
              setNotice('')
              setError('')
            }}
          >
            {editing ? 'Close' : 'Edit attempts'}
          </button>
        )}
      </div>
      {editing && (
        <form
          className="player-adjust"
          onSubmit={(event) => {
            event.preventDefault()
            void save(count)
          }}
        >
          <fieldset disabled={busy} className="row wrap">
            <label htmlFor={'count-' + id}>Attempts left today</label>
            <div className="row">
              <button
                className="icon-button"
                type="button"
                aria-label="Subtract one"
                disabled={count <= 0}
                onClick={() => setValue(String(count - 1))}
              >
                <Minus />
              </button>
              <input
                id={'count-' + id}
                type="number"
                required
                min={0}
                max={10000}
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
              <button
                className="icon-button"
                type="button"
                aria-label="Add one"
                disabled={count >= 10000}
                onClick={() => setValue(String(count + 1))}
              >
                <Plus />
              </button>
            </div>
            <button className="primary" type="submit" disabled={count === remaining}>
              Save attempts
            </button>
            <button className="text-button" type="button" onClick={() => void save(null)}>
              Restore daily allowance
            </button>
          </fieldset>
          {error && <Problem message={error} retry={reload} />}
          <ChangeHistory id={id} />
        </form>
      )}
      {notice && (
        <p className="save-note" role="status">
          {notice}
        </p>
      )}
    </article>
  )
}

export function AdminLinks({ players = false }: { players?: boolean }) {
  return (
    <div className="admin-links row wrap">
      <a className="button secondary" href="#admin" aria-current={!players ? 'page' : undefined}>
        <Settings /> Models
      </a>
      <a
        className="button secondary"
        href="#admin/players"
        aria-current={players ? 'page' : undefined}
      >
        <Users /> Players
      </a>
    </div>
  )
}

export function Players() {
  return (
    <div className="admin">
      <div className="page-heading">
        <div>
          <div className="overline">Admin</div>
          <h1>Player accounts</h1>
          <p>Manage attempts across solo matches and duels. Changes reset at midnight UTC.</p>
        </div>
        <AdminLinks players />
      </div>
      <section className="panel">
        <DirectoryView
          size={20}
          render={(data, reload) => (
            <>
              <p className="section-help">
                Daily allowance · {data.daily_quota} per player. Admins have unlimited attempts.
                Model limits still apply.
              </p>
              {data.players.map((p) => (
                <PlayerRow key={p.id} player={p} day={data.day} reload={reload} />
              ))}
            </>
          )}
        />
      </section>
    </div>
  )
}
