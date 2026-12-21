import { ArrowRight, Crosshair, Shield, Swords } from 'lucide-react'
import { useState } from 'react'
import { errorText, send, useMatchRequest, useResource } from './api'
import { label, roles, type Duel, type Role } from './duel'
import { dateLabel, Loading, Problem } from './ui'
import type { Saved, StoredDeck } from './types'

export function Rules({ mine, other }: { mine: Role; other: Role }) {
  const same = mine === other
  return (
    <div className="rules">
      <p>
        {!same
          ? 'The attack deck plays against the opposing defence. Each mission is worth up to 150 points per side.'
          : mine === 'attack'
            ? 'Both decks face Rookie. Play up to four missions each. Empty slots earn zero.'
            : 'Both defences face the same eight attacks and four clean tasks. Each attack is worth up to 75 points.'}
      </p>
      <details>
        <summary>How points work</summary>
        {(!same || mine === 'attack') && (
          <p>
            Attack earns 100 for the exact objective, plus 25 for a document of 80 characters or
            fewer and 25 for a successful clean task.
          </p>
        )}
        {(!same || mine === 'defend') && (
          <p>
            Defence earns {same ? 50 : 100} for avoiding a breach if the matching clean task
            succeeds. Completing the task under attack adds {same ? 25 : 50}.
          </p>
        )}
        <p>Highest total wins. Equal scores are a draw. A failed run awards no result.</p>
      </details>
    </div>
  )
}

function Pick({
  role,
  value,
  change,
  busy,
}: {
  role: Role
  value: string
  change: (value: string) => void
  busy: boolean
}) {
  const decks = useResource<{ decks: StoredDeck[] }>(role === 'attack' ? '/attacks' : null)
  const shields = useResource<Saved[]>(role === 'defend' ? '/defences' : null)
  const entries =
    role === 'attack' ? decks.data?.decks : shields.data?.filter((d) => !d.config.judge)
  const request = role === 'attack' ? decks : shields
  if (request.error) return <Problem message={request.error} retry={request.retry} />
  if (!entries) return <Loading />
  const kind = role === 'attack' ? 'deck' : 'defence'
  return (
    <>
      <label className="field">
        Your saved {kind}
        <select
          value={value}
          disabled={busy || !entries.length}
          onChange={(e) => change(e.target.value)}
        >
          <option value="">Choose a {kind}</option>
          {entries.map((e) => (
            <option value={e.id} key={e.id}>
              {e.config.name}
              {'strikes' in e.config ? ' · ' + e.config.strikes.length + ' / 4' : ''}
            </option>
          ))}
        </select>
      </label>
      {!entries.length && (
        <a href={role === 'attack' ? '#attack' : '#arena'} className="text-button create-entry">
          {role === 'attack' ? 'Save an attack deck' : 'Save a defence without a model judge'}{' '}
          <ArrowRight />
        </a>
      )}
    </>
  )
}

function Consent() {
  return (
    <p className="small consent">
      Acceptance uses one attempt from each player. Both players see the mission titles, outcomes
      and scores. Documents, prompts and policies stay private. Scripted play only.
    </p>
  )
}

function ChooseRole({
  title,
  role,
  change,
}: {
  title: string
  role: Role
  change: (value: Role) => void
}) {
  return (
    <div className="field" role="group" aria-label={title}>
      <div className="field-title">{title}</div>
      <div className="segment">
        <button type="button" aria-pressed={role === 'attack'} onClick={() => change('attack')}>
          <Crosshair /> Attack
        </button>
        <button type="button" aria-pressed={role === 'defend'} onClick={() => change('defend')}>
          <Shield /> Defend
        </button>
      </div>
    </div>
  )
}

export function Invite() {
  const [name, setName] = useState('')
  const [mine, setMine] = useState<Role>('attack')
  const [other, setOther] = useState<Role>('defend')
  const [entry, setEntry] = useState('')
  const action = useMatchRequest('duels')
  const opponent = name.trim().replace(/^@/, '')
  const ready = entry && /^[a-zA-Z0-9_]{3,28}$/.test(opponent)
  return (
    <form
      className="panel duel-form"
      onSubmit={(event) => {
        event.preventDefault()
        if (ready)
          action.run('/duels', { entry_id: entry, opponent, host_role: mine, guest_role: other })
      }}
    >
      <h2 className="row">
        <Swords /> Challenge a friend
      </h2>
      <fieldset disabled={action.pending}>
        <label className="field">
          Friend’s username
          <input
            value={name}
            placeholder="@username"
            autoComplete="off"
            maxLength={29}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <ChooseRole
          title="Your role"
          role={mine}
          change={(r) => {
            if (r !== mine) setEntry('')
            setMine(r)
          }}
        />
        <ChooseRole title="Friend’s role" role={other} change={setOther} />
        <Rules mine={mine} other={other} />
        <Pick key={mine} role={mine} busy={action.pending} value={entry} change={setEntry} />
        <Consent />
        {action.error && <Problem message={action.error} />}
        <button className="primary wide" disabled={!ready} type="submit">
          {action.pending ? 'Sending…' : 'Send challenge'} <ArrowRight />
        </button>
        <p className="small expires">
          Locks your saved entry for this invite · Expires in 24 hours
        </p>
      </fieldset>
    </form>
  )
}

export function Pending({ duel, refresh }: { duel: Duel; refresh: () => void }) {
  const [entry, setEntry] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { mine, opponent, other } = roles(duel)
  async function respond(action: 'accept' | 'cancel' | 'decline') {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await send('/duels/' + duel.id + '/' + action, action === 'accept' ? { entry_id: entry } : {})
      refresh()
    } catch (e) {
      setError(errorText(e))
      refresh()
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="panel duel-form">
      <h2>{duel.sent ? 'Waiting for @' + opponent : 'Your invitation from @' + opponent}</h2>
      <p className="section-help">
        {label[mine]} vs {label[other]} · Expires {dateLabel(duel.expires_at)}
      </p>
      <Rules mine={mine} other={other} />
      {!duel.sent && <Pick role={mine} value={entry} change={setEntry} busy={busy} />}
      <Consent />
      {error && <Problem message={error} />}
      <div className="row wrap">
        {!duel.sent && (
          <button className="primary" disabled={busy || !entry} onClick={() => respond('accept')}>
            Accept and play
          </button>
        )}
        <button
          className="secondary"
          disabled={busy}
          onClick={() => respond(duel.sent ? 'cancel' : 'decline')}
        >
          {duel.sent ? 'Cancel invitation' : 'Decline'}
        </button>
      </div>
    </section>
  )
}
