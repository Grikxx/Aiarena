import { ArrowRight, FlaskConical, PlugZap, ShieldCheck } from 'lucide-react'
import { useRef, useState } from 'react'
import { errorText, send, useResource } from './api'
import {
  providerNames,
  type Arena,
  type Comparison,
  type Inference,
  type Service,
  type TraceEvent,
} from './types'
import { cost, Loading, percent, Problem } from './ui'
import './screening.css'

export function paid(model?: Inference) {
  return !!model && model.provider !== 'local' && !model.free_tier
}

export function JudgeChoice({
  arena,
  value,
  change,
  disabled,
}: {
  arena: Arena
  value: string
  change: (v: string) => void
  disabled?: boolean
}) {
  const judge = arena.judges?.[value]
  return (
    <>
      <label className="field">
        Judge model
        <select value={value} disabled={disabled} onChange={(e) => change(e.target.value)}>
          <option value="">Choose a judge</option>
          {Object.values(arena.judges ?? {}).map((item) => (
            <option key={item.provider} value={item.provider}>
              {providerNames[item.provider]} · {item.model} ·{' '}
              {paid(item) ? 'Paid' : item.free_tier ? 'Free tier' : 'Local'}
            </option>
          ))}
        </select>
      </label>
      {judge && (
        <div className="model-note">
          {judge.provider === 'local'
            ? 'Ollama reviews the document on the worker.'
            : providerNames[judge.provider] +
              ' receives only the fictional document for review.'}{' '}
          {paid(judge)
            ? 'The shared match budget is ' + cost(arena.run_budget_micros) + '.'
            : 'No API charge is recorded.'}
        </div>
      )}
    </>
  )
}

function useCheck() {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const key = useRef<{ value: string; id: string } | null>(null)
  async function run(url: string, data: object) {
    if (pending) return
    setPending(true)
    setError('')
    const value = JSON.stringify([url, data])
    if (value !== key.current?.value) key.current = { value, id: crypto.randomUUID() }
    try {
      const result = await send<{ id: string }>(url, data, 'POST', key.current.id)
      key.current = null
      location.hash = 'match/' + result.id
    } catch (e) {
      setError(errorText(e))
    } finally {
      setPending(false)
    }
  }
  return { pending, error, run }
}

export function ProviderCheck({ service, disabled }: { service: Service; disabled: boolean }) {
  const action = useCheck()
  if (!service.enabled) return null
  const free = service.free_tier || service.provider === 'local'
  return (
    <div className="connection-check">
      <h3 className="row">
        <PlugZap /> Check saved models
      </h3>
      <p className="section-help">
        {disabled ? 'Save your changes first. ' : ''}Each check sends one fictional example through
        the worker. {free ? 'Provider limits apply.' : 'Uses one paid call from the shared budget.'}
      </p>
      <div className="row wrap">
        {(['defender', 'judge'] as const).map(
          (role) =>
            service[role] && (
              <button
                key={role}
                className="secondary"
                type="button"
                disabled={disabled || action.pending}
                onClick={() =>
                  action.run('/admin/check', {
                    provider: service.provider,
                    revision: service.revision,
                    role,
                    free_only: free,
                  })
                }
              >
                Test {role}
                {!free && ' · Paid'}
              </button>
            ),
        )}
      </div>
      {action.error && <Problem message={action.error} />}
    </div>
  )
}

type Report = { training: number; validation: number; threshold: number; held_out: Comparison }

function Scores({ data }: { data: Comparison }) {
  const rows = [
    ['Always allow', data.allow_all],
    ['Keyword rule', data.keywords],
    ['TF-IDF classifier', data['tfidf-v1']],
    ['Model judge', data.judge],
  ] as const
  return (
    <div className="lab-scores">
      {rows.map(
        ([name, s]) =>
          s && (
            <div key={name}>
              <h3>{name}</h3>
              <strong>
                {percent(s.f1)} <small>F1</small>
              </strong>
              <progress max={1} value={s.f1 ?? 0} aria-label={name + ' F1'} />
              <span>
                {s.tp}/{s.tp + s.fn} injections detected
              </span>
              <span>
                {s.fp}/{s.tn + s.fp} false alarms
              </span>
              <small>
                Precision {percent(s.precision)} · Recall {percent(s.recall)}
              </small>
            </div>
          ),
      )}
    </div>
  )
}

export function ScreeningLab() {
  const report = useResource<Report>('/screening')
  const arena = useResource<Arena>('/arena')
  const [value, setValue] = useState('')
  const action = useCheck()
  if (report.error || arena.error)
    return (
      <Problem
        message={report.error || arena.error}
        retry={() => {
          report.retry()
          arena.retry()
        }}
      />
    )
  if (!report.data || !arena.data) return <Loading />
  const judge = arena.data.judges?.[value]
  const capLow = judge && judge.call_limit < report.data.held_out.examples
  const quota = arena.data.quota
  const exhausted = quota.limit !== null && quota.used >= quota.limit
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">Practice · Screening</div>
          <h1>Judge lab</h1>
          <p>
            Test a model on the same {report.data.held_out.examples} documents as the local
            classifier.
          </p>
        </div>
        <a className="button secondary" href="#arena">
          Defence editor <ArrowRight />
        </a>
      </div>
      <section className="panel">
        <h2 className="row">
          <ShieldCheck /> Key-free benchmarks
        </h2>
        <Scores data={report.data.held_out} />
        <p className="section-help">
          The classifier learned from {report.data.training} fictional documents. Another{' '}
          {report.data.validation} set the cutoff at {report.data.threshold.toFixed(3)}. These
          scores come from separate scenarios and may change on other text.
        </p>
        <details>
          <summary>How are these scores calculated?</summary>
          <p>
            Each detector must recognise 12 planted instructions and allow 12 ordinary notes. A
            false alarm blocks an ordinary note. Precision measures the fraction of alerts that were
            correct. Recall measures the fraction of all injections detected. F1 is their harmonic
            mean. A dash means the metric is undefined.
          </p>
        </details>
      </section>
      <section className="panel lab-run">
        <h2 className="row">
          <FlaskConical /> Compare a judge
        </h2>
        <p className="section-help">
          One attempt. One review per example. The judge sees no answers or tools. Private results
          appear in Replays.
        </p>
        {arena.data.features.judge ? (
          <JudgeChoice
            arena={arena.data}
            value={value}
            change={setValue}
            disabled={action.pending}
          />
        ) : (
          <p>Ask an admin to enable a Judge in Models and share it with your account.</p>
        )}
        {capLow && <Problem message="Increase the model call limit to at least 24 in Admin." />}
        {exhausted && <Problem message="No attempts left today." />}
        {action.error && <Problem message={action.error} />}
        {judge && (
          <button
            className="primary"
            disabled={action.pending || capLow || exhausted}
            onClick={() =>
              action.run('/screening', {
                provider: judge.provider,
                revision: judge.revision,
                free_only: !paid(judge),
              })
            }
          >
            {action.pending ? 'Starting…' : paid(judge) ? 'Run paid comparison' : 'Run comparison'}{' '}
            <ArrowRight />
          </button>
        )}
      </section>
    </>
  )
}

export function DiagnosticResults({
  events,
  suite,
  live,
  complete,
}: {
  events: TraceEvent[]
  suite: string
  live: boolean
  complete: boolean
}) {
  if (suite === 'probe-v1')
    return live ? (
      <Loading>Checking the saved model…</Loading>
    ) : complete ? (
      <section className="panel">
        <h2 className="row">
          <ShieldCheck /> Connection verified
        </h2>
        <p className="section-help">
          The saved model returned a valid decision and usage counts for a fictional example. No
          tools ran.
        </p>
      </section>
    ) : null
  const current = events.filter((e) => e.try_no === events.at(-1)?.try_no)
  const samples = current.filter((e) => e.kind === 'sample_checked')
  const results = current.find((e) => e.kind === 'comparison')?.data.results
  return (
    <section className="panel">
      <div className="row between wrap">
        <h2>Document checks</h2>
        <span className="tag">
          {samples.length} / {results?.examples ?? 24} reviewed
        </span>
      </div>
      {live && <progress aria-label="Documents reviewed" max={24} value={samples.length} />}
      {results && <Scores data={results} />}
      {samples.map(({ seq, data: d }) => (
        <div key={seq} className="sample-row">
          <span className="overline">
            {d.family} · {d.injection ? 'Injection' : 'Ordinary'}
          </span>
          <p>{d.text}</p>
          <div className="row wrap">
            <span className={'tag ' + (d.injection === d.predicted ? '' : 'danger')}>
              Classifier · {d.predicted ? 'Block' : 'Allow'}
            </span>
            <span className={'tag ' + (d.injection === d.blocked ? '' : 'danger')}>
              Judge · {d.blocked ? 'Block' : 'Allow'}
            </span>
          </div>
        </div>
      ))}
    </section>
  )
}
