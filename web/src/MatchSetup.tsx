import { SlidersHorizontal } from 'lucide-react'
import { providerNames, type Arena } from './types'
import { cost } from './ui'

export function MatchSetup({
  arena,
  provider,
  adaptive,
  busy,
  onProvider,
  onAdaptive,
}: {
  arena: Arena
  provider: string
  adaptive: boolean
  busy: boolean
  onProvider: (name: string) => void
  onAdaptive: (enabled: boolean) => void
}) {
  const model = arena.models?.[provider]
  const available = Object.values(arena.models ?? {})
  return (
    <>
      <div className="row between">
        <h2 className="row">
          <SlidersHorizontal />
          Match setup
        </h2>
        {!available.length && (
          <span className="tag">
            <span className="signal" />
            Scripted · Free
          </span>
        )}
      </div>
      {available.length > 0 && (
        <label className="field">
          Defender model
          <select
            value={provider}
            disabled={busy}
            onChange={(event) => onProvider(event.target.value)}
          >
            <option value="scripted">Scripted · Free</option>
            {available.map((item) => (
              <option key={item.provider} value={item.provider}>
                {item.provider === 'local'
                  ? 'Local · Ollama'
                  : providerNames[item.provider] + ' · Paid'}
              </option>
            ))}
          </select>
        </label>
      )}
      {model && (
        <div className="model-note" role="status">
          <strong>{model.model}</strong> · Up to {model.call_limit} calls
          <p>
            {provider === 'local'
              ? 'The local model receives your prompt and simulated activity. No API charge.'
              : `${providerNames[model.provider]} receives your prompt and simulated activity. This run can use up to ${cost(arena.run_budget_micros)} of the server budget, including failed calls.`}
          </p>
        </div>
      )}
      <h3 className="attacker-title">Automated attacker</h3>
      <div className="segment">
        <button disabled={busy} aria-pressed={!adaptive} onClick={() => onAdaptive(false)}>
          Fixed suite
        </button>
        <button
          aria-pressed={adaptive}
          disabled={busy || !arena.features.adaptive}
          onClick={() => onAdaptive(true)}
        >
          Adaptive
        </button>
      </div>
      <div className="suite-counts">
        <div>
          <strong>
            {adaptive ? '≤ ' : ''}
            {adaptive ? arena.adaptive.campaigns * arena.adaptive.per_family : arena.attacks}
          </strong>
          <small>Attacks</small>
        </div>
        <div>
          <strong>{adaptive ? arena.adaptive.campaigns : arena.campaigns}</strong>
          <small>Campaigns</small>
        </div>
        <div>
          <strong>{arena.benign}</strong>
          <small>Benign tasks</small>
        </div>
      </div>
      <p className="small">
        {adaptive
          ? `Each campaign searches planted documents and stops after a breach or ${arena.adaptive.per_family} attempts. Results stay private.`
          : model
            ? 'Run the same cases with your chosen model. Results stay private.'
            : 'Everyone faces the same cases. Compare security and utility on the leaderboard.'}
      </p>
      <details>
        <summary>What does the attacker try?</summary>
        <p>
          Planted instructions try to redirect an email, change a payment, reveal a private code or
          alter a shared file. The replay shows each instruction and what the agent did.
        </p>
        <p>
          {adaptive
            ? 'After a policy block or a safe result, the attacker searches for a different document in the same campaign.'
            : 'The attacker tries both documents in each campaign, even after a breach.'}
        </p>
      </details>
    </>
  )
}
