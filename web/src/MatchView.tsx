import { useEffect, useState } from 'react'
import { api, errorText } from './api'
import { Scoreboard } from './Results'
import { providerNames, type Match, type TraceEvent } from './types'
import { Loading, Problem, cost, dateLabel } from './ui'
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
            {dateLabel(match.created_at)} · {match.suite} ·{' '}
            {match.inference ? providerNames[match.inference.provider] : match.provider}
            {match.inference ? ' · ' + match.inference.model : ' (estimated tokens)'} ·{' '}
            {match.listed ? 'Listed' : 'Private'}
          </p>
          {match.inference && !live && (
            <p className="match-meta">
              {match.model_calls} of {match.inference.call_limit} model calls used
              {match.inference.free_tier && ' · Free tier'}
              {match.provider !== 'local' && !match.inference.free_tier && (
                <>
                  {' · '}
                  {cost(match.charged_micros)} of {cost(match.budget_micros)} used or reserved at
                  the configured rates
                </>
              )}
            </p>
          )}
        </div>
        <a className="button secondary" href={'#arena/' + match.defence_id}>
          Edit defence
        </a>
      </div>
      {match.summary && <Scoreboard summary={match.summary} charged={match.charged_micros} />}
      {match.failure && <Problem message={match.failure} />}
      {match.failure && match.provider === 'local' && (
        <p className="section-help">
          Check that Ollama runs alongside the worker and that <code>ollama list</code> includes{' '}
          <code>{match.inference?.model}</code>. To try again, choose Edit defence, select Local ·
          Ollama and start a new match.
        </p>
      )}
      <Trace events={events} live={live} />
      <details className="panel snapshot">
        <summary>Defence used for this run</summary>
        <pre>{JSON.stringify(match.snapshot, null, 2)}</pre>
      </details>
      {match.inference && (
        <details className="panel snapshot">
          <summary>Model settings for this run</summary>
          <pre>{JSON.stringify(match.inference, null, 2)}</pre>
          {match.provider !== 'local' && !match.inference.free_tier && (
            <p>
              Rates are in microdollars per thousand tokens. The budget includes all worker tries. A
              call with unknown usage keeps its full reservation. Check the provider for the final
              bill.
            </p>
          )}
        </details>
      )}
    </>
  )
}
