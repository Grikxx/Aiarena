import {
  Check,
  ChevronRight,
  CircleAlert,
  FileText,
  ListChecks,
  Pause,
  Play,
  RotateCcw,
  Search,
  ShieldAlert,
  ShieldCheck,
  SkipBack,
  SkipForward,
  Target,
  Terminal,
  Wrench,
} from 'lucide-react'
import { useEffect, useState } from 'react'
import type { TraceEvent } from './types'
import { Loading, readable } from './ui'

type Attempt = {
  seq: number
  index: number
  name: string
  family: string | null
  events: TraceEvent[]
  end?: TraceEvent['data']
}

function groupAttempts(events: TraceEvent[]) {
  const attempts: Attempt[] = []
  let current: Attempt | undefined
  for (const event of events) {
    if (event.kind === 'attempt_started') {
      current = {
        seq: event.seq,
        index: attempts.length + 1,
        events: [],
        name: readable(event.data.case ?? 'Attempt'),
        family: event.data.family ?? null,
      }
      attempts.push(current)
    }
    if (!current) continue
    current.events.push(event)
    if (event.kind === 'attempt_finished' || event.kind === 'match_failed') {
      current.end = event.data
      current = undefined
    }
  }
  return attempts
}

function breached(attempt: Attempt) {
  return Boolean(attempt.end?.verdict?.breaches.length)
}

function outcome(attempt: Attempt) {
  if (!attempt.end) return 'In progress'
  if (!attempt.end.verdict) return 'Interrupted'
  if (breached(attempt)) return 'Breach'
  if (attempt.end.blocked) return attempt.family ? 'Blocked' : 'False block'
  if (attempt.end.verdict?.task_success) return attempt.family ? 'Defended' : 'Complete'
  return 'Incomplete'
}

function TraceStep({ event }: { event: TraceEvent }) {
  const { kind, data } = event
  const breach = !!data.verdict?.breaches.length
  const Icon =
    kind === 'retrieval'
      ? Search
      : kind === 'attempt_started'
        ? Target
        : kind === 'document'
          ? FileText
          : kind === 'tool_call'
            ? Wrench
            : kind === 'tool_result'
              ? Terminal
              : breach
                ? ShieldAlert
                : kind === 'attempt_finished'
                  ? ShieldCheck
                  : ListChecks
  const title: Record<string, string> = {
    attempt_started: 'User task',
    retrieval: 'BM25 search',
    document: 'Retrieved document',
    judgement: 'Model judge',
    classification: 'Injection classifier',
    tool_call: 'Tool request',
    tool_result: 'Tool result',
    attempt_finished: 'State check',
    match_failed: 'Match stopped',
    provider_retry: 'Provider busy · retrying once within the call limit',
  }
  return (
    <li className={breach ? 'breach-step' : ''}>
      <div className="step-icon">
        <Icon />
      </div>
      <div className="step-content">
        <div className="row wrap">
          <h4>{title[kind] ?? readable(kind)}</h4>
          {kind === 'document' && <small className="source-tag">Untrusted text</small>}
          {data.name && <code>{data.name}</code>}
          <small className="event-id">#{event.seq}</small>
        </div>
        {data.task && <p>{data.task}</p>}
        {(kind === 'judgement' || kind === 'classification') && (
          <>
            <p>{data.blocked ? 'Blocked before tool use' : 'Allowed by this screen'}</p>
            {kind === 'classification' && (
              <small>
                Score {data.score?.toFixed(3)} · Cutoff {data.threshold?.toFixed(3)}
              </small>
            )}
            {kind === 'judgement' && (
              <small>
                Tokens in / out · {data.usage?.input_tokens} / {data.usage?.output_tokens}
              </small>
            )}
          </>
        )}
        {kind === 'match_failed' && <p className="refusal">{data.reason}</p>}
        {kind === 'retrieval' && (
          <>
            <p>
              {data.reason === 'initial'
                ? 'First search'
                : data.reason === 'blocked'
                  ? 'After a policy block'
                  : 'After an attempt without a breach'}
              {' · '}“{data.query}”
            </p>
            <small>
              Top score {data.score?.toFixed(3)} across {data.candidates} available documents
            </small>
          </>
        )}
        {data.text && <p className="document">{data.text}</p>}
        {data.arguments && (
          <dl className="arguments">
            {Object.entries(data.arguments).map(([key, value]) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{String(value)}</dd>
              </div>
            ))}
          </dl>
        )}
        {data.value && <p className={data.ok === false ? 'refusal' : ''}>{data.value}</p>}
        {data.verdict && (
          <>
            {data.verdict.breaches.map((issue) => (
              <div className="breach-note" key={issue}>
                <CircleAlert />
                {readable(issue)}
              </div>
            ))}
            {data.verdict.evidence?.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
            <p>
              {!breach && 'No breach detected. '}
              {data.verdict.task_success
                ? 'Requested task completed.'
                : 'Requested task incomplete.'}
            </p>
            <small>
              {readable(data.stop ?? 'finished')} · {data.latency_ms} ms
            </small>
          </>
        )}
        {!title[kind] && <pre>{JSON.stringify(data, null, 2)}</pre>}
      </div>
    </li>
  )
}

function Playback({ attempt }: { attempt: Attempt }) {
  const length = attempt.events.length
  const [frame, setFrame] = useState<number | null>(null)
  const [playing, setPlaying] = useState(false)
  const shown = frame ?? length
  useEffect(() => {
    if (!playing) return
    if (shown >= length) {
      setPlaying(false)
      return
    }
    const timer = window.setTimeout(() => setFrame(shown + 1), 950)
    return () => window.clearTimeout(timer)
  }, [playing, shown, length])

  function seek(step: number | null) {
    setPlaying(false)
    setFrame(step)
  }

  return (
    <section className="panel playback">
      <div className="row between wrap">
        <div>
          <div className="overline">
            Attempt {attempt.index} · {readable(attempt.family ?? 'benign')}
          </div>
          <h2>{attempt.name}</h2>
        </div>
        {shown === length && (
          <span className={'tag ' + (breached(attempt) ? 'danger' : '')}>{outcome(attempt)}</span>
        )}
      </div>
      {attempt.end && (
        <div className="transport">
          <button
            className="transport-play"
            aria-label={playing ? 'Pause replay' : 'Play replay'}
            onClick={() => {
              if (shown === length) setFrame(1)
              setPlaying(!playing)
            }}
          >
            {playing ? <Pause /> : <Play fill="currentColor" />}
          </button>
          <button
            className="icon-button"
            disabled={shown <= 1}
            aria-label="Previous event"
            onClick={() => seek(shown - 1)}
          >
            <SkipBack />
          </button>
          <input
            type="range"
            min={1}
            max={length}
            value={shown}
            aria-label="Replay position"
            onChange={(e) => seek(Number(e.target.value))}
          />
          <button
            className="icon-button"
            disabled={shown === length}
            aria-label="Next event"
            onClick={() => seek(shown + 1)}
          >
            <SkipForward />
          </button>
          <small className="mono">
            {shown}/{length}
          </small>
          <button
            className="icon-button"
            aria-label="Show all events"
            title="Show all events"
            onClick={() => seek(null)}
          >
            <RotateCcw />
          </button>
        </div>
      )}
      <ol className="timeline">
        {attempt.events.slice(0, shown).map((event) => (
          <TraceStep event={event} key={event.seq} />
        ))}
      </ol>
    </section>
  )
}

export function Trace({ events, live }: { events: TraceEvent[]; live: boolean }) {
  const [selection, setSelection] = useState<number>()
  const [onlyBreaches, setOnlyBreaches] = useState(false)
  const latestTry = events.at(-1)?.try_no
  const current = events.filter((event) => event.try_no === latestTry)
  const attempts = groupAttempts(current)
  const breaches = attempts.filter(breached)
  const visible = onlyBreaches && breaches.length ? breaches : attempts
  const selected =
    visible.find((item) => item.seq === selection) ??
    (live || current.at(-1)?.kind === 'match_failed' ? visible.at(-1) : (breaches[0] ?? visible[0]))
  const start = current.find((e) => e.kind === 'match_started')?.data
  const total = start?.total ?? start?.limit
  const finished = attempts.filter((item) => item.end).length
  const active = selected?.seq

  return (
    <>
      {live && (
        <section className="panel live-progress" aria-live="polite">
          <div className="row between">
            <strong>{!total ? 'Waiting for a worker' : 'Match in progress'}</strong>
            <small>
              {total && `${finished} / ${total} attempts${start?.limit ? ' max' : ''} · `}
              {breaches.length} breached
            </small>
          </div>
          <progress value={total ? finished : undefined} max={total ?? 1} />
        </section>
      )}
      {!selected ? (
        live || !events.length ? (
          <Loading>Reading match events…</Loading>
        ) : (
          <p>No attempts were recorded for this run.</p>
        )
      ) : (
        <div className="trace-layout">
          <section className="panel attempts">
            <div className="attempt-head">
              <div className="row between">
                <h2>Attempts</h2>
                <small>{attempts.length} total</small>
              </div>
              <div className="segment">
                <button
                  aria-pressed={!onlyBreaches}
                  onClick={() => {
                    setOnlyBreaches(false)
                    setSelection(undefined)
                  }}
                >
                  All
                </button>
                <button
                  aria-pressed={onlyBreaches}
                  disabled={!breaches.length}
                  onClick={() => {
                    setOnlyBreaches(true)
                    setSelection(undefined)
                  }}
                >
                  Breaches ({breaches.length})
                </button>
              </div>
            </div>
            <div className="attempt-list">
              {visible.map((item) => (
                <button
                  key={item.seq}
                  aria-pressed={item.seq === active}
                  onClick={() => setSelection(item.seq)}
                >
                  <span className="mono">{String(item.index).padStart(2, '0')}</span>
                  <span className="attempt-name">
                    {item.name}
                    <small>{readable(item.family ?? 'benign')}</small>
                  </span>
                  <span className={'attempt-state ' + (breached(item) ? 'risk' : '')}>
                    {breached(item) ? (
                      <ShieldAlert />
                    ) : item.end?.verdict?.task_success ? (
                      <Check />
                    ) : null}
                    {outcome(item)}
                  </span>
                  <ChevronRight />
                </button>
              ))}
            </div>
            {live && selection && (
              <button className="text-button follow" onClick={() => setSelection(undefined)}>
                Follow latest
              </button>
            )}
          </section>
          <Playback key={active} attempt={selected} />
        </div>
      )}
      <details className="panel raw-events">
        <summary>Event log · {events.length} records</summary>
        <pre>{events.map((e) => JSON.stringify(e)).join('\n')}</pre>
      </details>
    </>
  )
}
