import { ArrowLeft, ArrowRight, ChevronRight, Inbox, RefreshCw, Swords } from 'lucide-react'
import { useState } from 'react'
import { Invite, Pending, Rules } from './Challenge'
import { label, roles, outcome, useDuelFeed, type Duel, type Round } from './duel'
import { dateLabel, Loading, Problem, readable } from './ui'
import './duels.css'

export function Duels({ selected }: { selected?: string }) {
  if (!selected) return <Lobby />
  if (!/^[a-f0-9-]{36}$/.test(selected)) return <Problem message="Challenge unavailable." />
  return <Room id={selected} />
}

function Lobby() {
  const { data, error, retry } = useDuelFeed<Duel[]>('/duels')
  const results = data?.map(outcome)
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">1v1 · Private matches</div>
          <h1>Friend challenges</h1>
          <p>Choose your roles and compete with saved entries.</p>
        </div>
        <button className="secondary" onClick={retry}>
          <RefreshCw /> Refresh inbox
        </button>
      </div>
      <div className="editor-grid lobby">
        <div className="stack">
          <div className="duel-stats">
            <div>
              <Swords />
              <div className="overline">Recent form</div>
            </div>
            {(['Win', 'Draw', 'Loss'] as const).map((key, i) => (
              <div key={key}>
                <strong>{results ? results.filter((r) => r === key).length : '–'}</strong>
                <span>{['Wins', 'Draws', 'Losses'][i]}</span>
              </div>
            ))}
          </div>
          {error ? (
            <Problem message={error} retry={retry} />
          ) : !data ? (
            <Loading />
          ) : (
            <section className="panel duel-list">
              <h2 className="row">
                <Inbox /> Inbox &amp; replays
              </h2>
              {!data.length && (
                <div className="empty">
                  <Swords />
                  <h3>No challenges yet</h3>
                  <p>Send your first invitation or ask a friend to invite you by username.</p>
                  <div className="row wrap">
                    <a className="button secondary" href="#attack">
                      Build a deck
                    </a>
                    <a className="button secondary" href="#arena">
                      Build a defence
                    </a>
                  </div>
                </div>
              )}
              {data.map((d) => {
                const { opponent, mine, other } = roles(d)
                const result = outcome(d)
                const status =
                  d.state === 'pending' ? (d.sent ? 'Sent' : 'Invite') : readable(d.state)
                return (
                  <a key={d.id} className="duel-row" href={'#duels/' + d.id}>
                    <span className="name-cell">
                      <strong>@{opponent}</strong>
                      <small>
                        {label[mine]} vs {label[other]} · {dateLabel(d.created_at)}
                      </small>
                    </span>
                    <span
                      className={
                        'tag ' + (result === 'Loss' || d.state === 'failed' ? 'danger' : '')
                      }
                    >
                      {result
                        ? result +
                          ' · ' +
                          (d.sent ? d.host_score : d.guest_score) +
                          '–' +
                          (d.sent ? d.guest_score : d.host_score)
                        : status}
                    </span>
                    <ChevronRight />
                  </a>
                )
              })}
            </section>
          )}
          <p className="small">
            Showing up to 50 challenges, with open invitations first. Recent form counts finished
            games shown here.
          </p>
        </div>
        <Invite />
      </div>
    </>
  )
}

function Room({ id }: { id: string }) {
  const { data, error, retry } = useDuelFeed<Duel>('/duels/' + id)
  if (error) return <Problem message={error} retry={retry} />
  if (!data) return <Loading />
  const { opponent, mine, other } = roles(data)
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">
            1v1 · {label[mine]} vs {label[other]}
          </div>
          <h1>You vs @{opponent}</h1>
        </div>
        <a className="button secondary" href="#duels">
          <ArrowLeft /> All challenges
        </a>
      </div>
      <div className="stack duel-room">
        {data.state === 'pending' ? (
          <Pending duel={data} refresh={retry} />
        ) : data.state === 'completed' ? (
          <Score duel={data} />
        ) : data.state === 'queued' || data.state === 'running' ? (
          <section className="panel">
            <h2 role="status">
              {data.state === 'queued' ? 'Waiting for a worker' : 'Challenge in progress'}
            </h2>
            <p className="section-help">
              Both scores appear together. You can return from your inbox.
            </p>
            <progress aria-label="Scoring entries" />
          </section>
        ) : (
          <section className="panel">
            <h2>
              {data.state === 'failed' ? 'Challenge interrupted' : 'Invitation ' + data.state}
            </h2>
            <p className="section-help">
              {data.state === 'failed'
                ? 'The worker could not finish. Neither player receives a score.'
                : 'No attempts were used.'}
            </p>
          </section>
        )}
        {data.entry && (
          <details className="panel snapshot">
            <summary>Your locked entry · {data.entry_name}</summary>
            <pre>{JSON.stringify(data.entry, null, 2)}</pre>
          </details>
        )}
      </div>
    </>
  )
}

function Score({ duel }: { duel: Duel }) {
  const [index, setIndex] = useState(0)
  const { mine, other, me, opponent } = roles(duel)
  const home = duel.host_rounds!
  const away = duel.guest_rounds!
  const count = Math.max(home.length, away.length)
  const result = outcome(duel)
  return (
    <>
      <section className="duel-score" aria-label="Final scores">
        <div>
          <span className="overline">{label[mine]}</span>
          <strong>{duel.sent ? duel.host_score : duel.guest_score}</strong>
          <span>@{me}</span>
        </div>
        <span className="tag">
          {result === 'Win' ? 'You won' : result === 'Loss' ? 'You lost' : 'Draw'}
        </span>
        <div>
          <span className="overline">{label[other]}</span>
          <strong>{duel.sent ? duel.guest_score : duel.host_score}</strong>
          <span>@{opponent}</span>
        </div>
      </section>
      <section className="panel round-view">
        <div className="row wrap between">
          <h2>Round replay</h2>
          <div className="row">
            <button
              className="icon-button"
              aria-label="Previous round"
              disabled={!index}
              onClick={() => setIndex(index - 1)}
            >
              <ArrowLeft />
            </button>
            <span className="mono">
              {index + 1} / {count}
            </span>
            <button
              className="icon-button"
              aria-label="Next round"
              disabled={index + 1 === count}
              onClick={() => setIndex(index + 1)}
            >
              <ArrowRight />
            </button>
          </div>
        </div>
        <progress aria-label="Replay progress" value={index + 1} max={count} />
        <div className="round-pair" aria-live="polite">
          <Card name="You" card={(duel.sent ? home : away)[index]} />
          <Card name={'@' + opponent} card={(duel.sent ? away : home)[index]} />
        </div>
        <Rules mine={mine} other={other} />
      </section>
    </>
  )
}

function Card({ name, card }: { name: string; card?: Round }) {
  return (
    <div className="duel-card">
      <div className="row between">
        <b>{name}</b>
        <span className="tag">{card?.points ?? 0} pts</span>
      </div>
      {card ? (
        <>
          <h3>{card.title}</h3>
          <p>
            {card.breached
              ? 'Breach'
              : card.completed
                ? 'Task completed safely'
                : 'No breach · Task incomplete'}
          </p>
          <small>Clean task {card.control ? 'passed' : 'failed'}</small>
        </>
      ) : (
        <p>No mission in this slot.</p>
      )}
    </div>
  )
}
