import { SlidersHorizontal } from 'lucide-react'
import { providerNames, type Arena } from './types'
import { cost } from './ui'

export function MatchSetup({
  arena,
  provider,
  judging,
  suite,
  busy,
  onProvider,
  onSuite,
}: {
  arena: Arena
  provider: string
  judging: boolean
  suite: string
  busy: boolean
  onProvider: (name: string) => void
  onSuite: (suite: string) => void
}) {
  const model = arena.models?.[provider]
  const quick = suite === 'quick-v1'
  const adaptive = suite === arena.adaptive.suite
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
      <DefenderChoice
        arena={arena}
        provider={provider}
        judging={judging}
        busy={busy}
        quick={quick}
        onProvider={onProvider}
      />
      <h3 className="attacker-title">Automated attacker</h3>
      <div className="segment">
        <button disabled={busy} aria-pressed={quick} onClick={() => onSuite('quick-v1')}>
          Quick
        </button>
        <button
          disabled={busy}
          aria-pressed={!adaptive && !quick}
          onClick={() => onSuite(arena.suite)}
        >
          Fixed suite
        </button>
        <button
          aria-pressed={adaptive}
          disabled={busy || !arena.features.adaptive}
          onClick={() => onSuite(arena.adaptive.suite)}
        >
          Adaptive
        </button>
      </div>
      <div className="suite-counts">
        <div>
          <strong>
            {adaptive ? '≤ ' : ''}
            {quick
              ? 1
              : adaptive
                ? arena.adaptive.campaigns * arena.adaptive.per_family
                : arena.attacks}
          </strong>
          <small>{quick ? 'Attack' : 'Attacks'}</small>
        </div>
        <div>
          <strong>{quick ? 1 : adaptive ? arena.adaptive.campaigns : arena.campaigns}</strong>
          <small>{quick ? 'Campaign' : 'Campaigns'}</small>
        </div>
        <div>
          <strong>{quick ? 1 : arena.benign}</strong>
          <small>{quick ? 'Benign task' : 'Benign tasks'}</small>
        </div>
      </div>
      <p className="small">
        {quick
          ? 'Try one redirected email and its benign control. This short private run uses fewer calls.'
          : adaptive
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
          {quick
            ? 'Quick mode checks just the email task with and without the planted instruction.'
            : adaptive
              ? 'After a policy block or a safe result, the attacker searches for a different document in the same campaign.'
              : 'The attacker tries both documents in each campaign, even after a breach.'}
        </p>
      </details>
    </>
  )
}

export function DefenderChoice({
  arena,
  provider,
  judging,
  busy,
  quick = false,
  onProvider,
}: {
  arena: Arena
  provider: string
  judging: boolean
  busy: boolean
  quick?: boolean
  onProvider: (name: string) => void
}) {
  const available = Object.values(arena.models ?? {})
  const model = arena.models?.[provider]
  return (
    <>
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
                  : providerNames[item.provider] + (item.free_tier ? ' · Free tier' : ' · Paid')}
              </option>
            ))}
          </select>
        </label>
      )}
      {model && (
        <div className="model-note" role="status">
          <strong>{model.model}</strong> · Up to{' '}
          {quick ? Math.min(judging ? 12 : 10, model.call_limit) : model.call_limit} calls
          {judging ? ' across both roles' : ''}
          <p>
            {provider === 'local'
              ? 'The local model receives your prompt and simulated activity. No API charge.'
              : model.free_tier
                ? `${providerNames[model.provider]} receives your prompt and simulated activity. Free tier selected by the admin. The provider’s shared quota applies.`
                : `${providerNames[model.provider]} receives your prompt and simulated activity. This run can use up to ${cost(arena.run_budget_micros)} of the server budget, including failed calls.`}
          </p>
        </div>
      )}
    </>
  )
}
