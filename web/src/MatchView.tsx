import { useEffect, useState } from 'react'
import { api, errorText } from './api'
import { Scoreboard } from './Results'
import type { Match, TraceEvent } from './types'
import { Loading, Problem, dateLabel } from './ui'
import { Trace } from './Trace'
import './match.css'

export function MatchView({ id }: { id: string }) {
  const [match, setMatch] = useState<Match>()
  const [events, setEvents] = useState<TraceEvent[]>([])
  const [error, setError] = useState('')
  const [reconnecting, setReconnecting] = useState(false)
  const path = '/matches/' + id

  useEffect(() => {
    const controller = new AbortController()
    const options = { signal: controller.signal }
    let source: EventSource | undefined

    async function load() {
      const details = await api<Match>(path, options)
      if (controller.signal.aborted) return
      setMatch(details)
      if (details.status === 'completed' || details.status === 'failed') {
        const stored = await api<TraceEvent[]>(path + '/events', options)
        if (!controller.signal.aborted) setEvents(stored)
        return
      }

      source = new EventSource('/api' + path + '/stream')
      source.onopen = () => setReconnecting(false)
      source.onmessage = (message) => {
        const event = JSON.parse(message.data) as TraceEvent
        setEvents((previous) =>
          (previous.at(-1)?.seq ?? 0) < event.seq ? [...previous, event] : previous,
        )
      }
      source.onerror = () => {
        if (source?.readyState === EventSource.CLOSED)
          setError('Stream closed. Reload to fetch the saved events.')
        else setReconnecting(true)
      }
      source.addEventListener('expired', () => {
        source?.close()
        window.dispatchEvent(new Event('session-expired'))
      })
      source.addEventListener('end', () => {
        source?.close()
        api<Match>(path, options)
          .then(setMatch)
          .catch((e) => {
            if (!controller.signal.aborted) setError(errorText(e))
          })
      })
    }
    load().catch((e) => {
      if (!controller.signal.aborted) setError(errorText(e))
    })
    return () => {
      controller.abort()
      source?.close()
    }
  }, [path])

  if (error) return <Problem message={error} retry={() => location.reload()} />
  if (!match) return <Loading />
  const live = !match.failure && !match.summary
  return (
    <>
      <div className="page-heading match-heading">
        <div>
          <div className="overline">
            {live ? 'Live match' : 'Match replay'}
            <span className={'tag ' + (match.failure ? 'danger' : '')}>
              {live && <span className="signal" />}
              {reconnecting ? 'Reconnecting' : live && events.length > 1 ? 'running' : match.status}
            </span>
          </div>
          <h1>{match.name}</h1>
          <p className="match-meta">
            {dateLabel(match.created_at)} · {match.suite} · {match.provider}
            {match.provider === 'scripted' && ' (estimated tokens)'} ·{' '}
            {match.listed ? 'Listed' : 'Private'}
          </p>
        </div>
        <a className="button secondary" href={'#arena/' + match.defence_id}>
          Edit defence
        </a>
      </div>
      {match.summary && <Scoreboard summary={match.summary} charged={match.charged_micros} />}
      {match.failure && <Problem message={match.failure} />}
      <Trace events={events} live={live} />
      <details className="panel snapshot">
        <summary>Defence used for this run</summary>
        <pre>{JSON.stringify(match.snapshot, null, 2)}</pre>
      </details>
    </>
  )
}
