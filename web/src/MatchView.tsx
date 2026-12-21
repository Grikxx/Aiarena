import { useEffect, useState } from 'react'
import { api, errorText } from './api'
import { DiagnosticResults, paid } from './Screening'
import { Scoreboard } from './Results'
import { providerNames, type Match, type TraceEvent } from './types'
import { Loading, Problem, cost, dateLabel } from './ui'
import { MissionScore } from './Missions'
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
  const check = match.suite === 'probe-v1'
  const diagnostic = check || match.suite === 'screen-v1'
  const judge = match.judge_inference
  const model = match.inference ?? judge
  const billed = paid(match.inference ?? undefined) || paid(judge ?? undefined)
  const localModel = [match.inference, judge].find((m) => m?.provider === 'local')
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
            {match.inference
              ? providerNames[match.inference.provider] + ' · ' + match.inference.model
              : !diagnostic
                ? 'scripted (estimated tokens)'
                : ''}
            {judge &&
              (diagnostic ? 'Judge · ' : ' · Judge · ') +
                providerNames[judge.provider] +
                ' · ' +
                judge.model}{' '}
            · {match.listed ? 'Listed' : 'Private'}
          </p>
          {model && !live && (
            <p className="match-meta">
              {match.model_calls} of {model.call_limit} model calls used
              {judge && ' · ' + match.judge_calls + ' judge calls'}
              {(match.inference?.free_tier || judge?.free_tier) && ' · Free tier'}
              {billed && (
                <>
                  {' · '}
                  {cost(match.charged_micros)} of {cost(match.budget_micros)} used or reserved at
                  the configured rates
                </>
              )}
            </p>
          )}
        </div>
        <a
          className="button secondary"
          href={
            match.attack
              ? '#attack/' + id
              : check
                ? '#admin'
                : diagnostic
                  ? '#lab'
                  : '#arena/' + match.defence_id
          }
        >
          {match.attack
            ? 'Edit attack'
            : check
              ? 'Model settings'
              : diagnostic
                ? 'Judge lab'
                : 'Edit defence'}
        </a>
      </div>
      {match.summary && match.attack && (
        <MissionScore summary={match.summary} target={match.snapshot.name} />
      )}
      {match.summary && !diagnostic && (
        <Scoreboard summary={match.summary} charged={match.charged_micros} />
      )}
      {match.failure && <Problem message={match.failure} />}
      {match.failure && localModel && match.failure.includes('Ollama') && (
        <p className="section-help">
          Check that Ollama runs alongside the worker and that <code>ollama list</code> includes{' '}
          <code>{localModel.model}</code>. Test the saved role in Admin before trying again.
        </p>
      )}
      {diagnostic ? (
        <DiagnosticResults
          suite={match.suite}
          events={events}
          live={live}
          complete={!!match.summary}
        />
      ) : (
        <Trace events={events} live={live} />
      )}
      {!diagnostic && (
        <details className="panel snapshot">
          <summary>Defence used for this run</summary>
          <pre>{JSON.stringify(match.snapshot, null, 2)}</pre>
        </details>
      )}
      {model && (
        <details className="panel snapshot">
          <summary>Model settings for this run</summary>
          <pre>
            {JSON.stringify(
              judge ? { defender: match.inference, judge } : match.inference,
              null,
              2,
            )}
          </pre>
          {billed && (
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
