import { KeyRound, Save, Trash2 } from 'lucide-react'
import { useRef, useState, type SubmitEvent } from 'react'
import { MoneyField, units, type useAdminSave } from './adminFields'
import { providerNames, type ModelTerms, type Service, type Settings } from './types'
import { cost } from './ui'

type Role = 'defender' | 'judge'

const examples = {
  local: 'qwen2.5:0.5b',
  openai: 'gpt-5.4-mini',
  gemini: 'gemini-2.5-flash-lite',
  anthropic: 'claude-haiku-5-5',
  groq: 'openai/gpt-oss-20b',
  openrouter: 'openai/gpt-oss-20b',
}

function terms(form: FormData, role: Role, local: boolean): ModelTerms | null {
  if (!form.has(role)) return null
  return {
    model: String(form.get(role)).trim(),
    input_micros_per_1k: local ? 0 : units(String(form.get(role + '-in')), 3),
    output_micros_per_1k: local ? 0 : units(String(form.get(role + '-out')), 3),
  }
}

function RoleFields({ service, role }: { service: Service; role: Role }) {
  const saved = service[role]
  const [active, setActive] = useState(!!saved || (role === 'defender' && !service.judge))
  const title = role === 'defender' ? 'Defender' : 'Judge'
  return (
    <div className="role-fields">
      <label className="role-toggle">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        {title}
      </label>
      <p className="small">
        {role === 'defender'
          ? 'Chooses actions in the simulated workspace.'
          : 'Save a separate model for document screening. Judge calls are currently off.'}
      </p>
      <fieldset className="model-fields" disabled={!active} hidden={!active}>
        <label className="field">
          {title} model ID
          <input
            name={role}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            maxLength={96}
            required
            defaultValue={saved?.model}
            placeholder={examples[service.provider]}
          />
        </label>
        {service.provider !== 'local' && (
          <div className="rate-fields">
            <MoneyField
              name={role + '-in'}
              label="Input / 1M"
              rate
              initial={saved?.input_micros_per_1k}
            />
            <MoneyField
              name={role + '-out'}
              label="Output / 1M"
              rate
              initial={saved?.output_micros_per_1k}
            />
          </div>
        )}
      </fieldset>
    </div>
  )
}

function hold(terms: ModelTerms) {
  return Math.ceil((16384 * terms.input_micros_per_1k + 512 * terms.output_micros_per_1k) / 1000)
}

export function ServiceForm({
  data,
  service,
  state,
  modified,
}: {
  data: Settings
  service: Service
  state: ReturnType<typeof useAdminSave>
  modified: () => void
}) {
  const key = useRef<HTMLInputElement>(null)
  const provider = service.provider
  const name = providerNames[provider]
  const local = provider === 'local'
  const path = '/providers/' + provider
  const [enabled, setEnabled] = useState(service.enabled)
  const [share, setShare] = useState(service.share)
  const minBudget = Math.min(data.limits.run_budget_micros, data.limits.daily_spend_micros)
  const needed = service.defender && hold(service.defender)

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const defender = terms(form, 'defender', local)
    const judge = terms(form, 'judge', local)
    if (enabled && !defender && !judge) {
      state.setError('Select a defender or judge before enabling the service.')
      return
    }
    for (const item of [defender, judge]) {
      if (!item) continue
      if (!item.model || /\s|\.\.|^sk-|^gsk_|^AIza|^AQ\.|:\/\//i.test(item.model)) {
        state.setError('Enter a model ID without spaces, URLs or credentials.')
        return
      }
      const rates = [item.input_micros_per_1k, item.output_micros_per_1k]
      if (!local && !rates.every((v) => v > 0 && v <= 1e8)) {
        state.setError(
          'Use positive prices up to $100,000 per million tokens with at most three decimal places.',
        )
        return
      }
    }
    const value = key.current?.value
    if (enabled && !local && !service.key_saved && !value) {
      state.setError('Enter the API key for this provider before enabling it.')
      return
    }
    if (key.current) key.current.value = ''
    void state.save(
      path,
      {
        revision: service.revision,
        options: { enabled, share, defender, judge },
        ...(value ? { api_key: value } : {}),
      },
      name + ' settings saved',
    )
  }

  function remove() {
    if (!window.confirm('Remove ' + name + ' settings and any saved key? This stops new calls.'))
      return
    if (key.current) key.current.value = ''
    void state.save(path, { revision: service.revision }, name + ' removed', 'DELETE')
  }

  return (
    <form onSubmit={submit} onChange={modified} method="post" autoComplete="off">
      <fieldset disabled={state.pending}>
        <div className="row between wrap">
          <h3>{name}</h3>
          <label className="switch-row">
            Enable {name}
            <input
              type="checkbox"
              role="switch"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
          </label>
        </div>
        {service.environment && (
          <p className="source-note">
            A server default is active. Saving or removing these settings overrides it.
            {!local && ' Add a new key to keep the service enabled.'}
          </p>
        )}
        {local ? (
          <p className="section-help">
            Enter an installed tag from <code>ollama list</code>, such as{' '}
            <code>{examples.local}</code>. Both roles can use the same tag. Local models use your
            computer without an API bill.
          </p>
        ) : (
          <>
            <label className="field">
              <span className="row between wrap">
                <span>{name} API key</span>
                {service.key_saved && (
                  <small className="row">
                    <KeyRound /> Key saved
                  </small>
                )}
              </span>
              <input
                type="password"
                autoComplete="off"
                spellCheck={false}
                ref={key}
                disabled={!data.vault_ready}
                minLength={8}
                maxLength={1024}
                placeholder={
                  service.key_saved
                    ? 'Leave blank to keep the saved key'
                    : 'Paste a key for ' + name
                }
              />
            </label>
            <p className="section-help">
              {!data.vault_ready
                ? 'Start a worker with its private key before saving a key.'
                : 'Keys are encrypted for the worker. Saving makes no test call.'}
            </p>
            <p className="small">
              Use a model ID available to your account, such as <code>{examples[provider]}</code>.
              Enter USD per million tokens. Round prices up to the nearest $0.001.
            </p>
          </>
        )}
        <RoleFields service={service} role="defender" />
        <RoleFields service={service} role="judge" />
        <label className="switch-row">
          <span>
            Share with all players
            <small>
              {local
                ? 'Players can use this worker’s local model.'
                : 'Players can use your API key against the shared budget.'}
            </small>
          </span>
          <input
            type="checkbox"
            role="switch"
            checked={share}
            onChange={(e) => setShare(e.target.checked)}
          />
        </label>
        {!!needed && service.enabled && (
          <p className="model-note">
            Each defender call reserves {cost(needed)} before usage is known.{' '}
            {needed > minBudget &&
              'Raise both budgets to at least this amount to make the defender available.'}
          </p>
        )}
        {(service.enabled || service.key_saved) && (
          <p className="section-help">
            Saving changes stops new calls on matches using the previous settings.
          </p>
        )}
        <div className="row between wrap service-actions">
          {(service.key_saved || service.defender || service.judge || service.environment) && (
            <button className="text-button remove" type="button" onClick={remove}>
              <Trash2 /> Remove settings
            </button>
          )}
          <button className="primary" type="submit">
            <Save /> {state.pending ? 'Saving…' : 'Save provider'}
          </button>
        </div>
      </fieldset>
    </form>
  )
}
