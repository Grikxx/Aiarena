import { KeyRound, Save, Trash2 } from 'lucide-react'
import { useRef, useState, type SubmitEvent } from 'react'
import { MoneyField, units, type useAdminSave } from './adminFields'
import { providerNames, type ModelTerms, type Service, type Settings } from './types'
import { SharePlayers } from './Players'
import { cost } from './ui'

type Role = 'defender' | 'judge'

const examples = {
  local: 'qwen2.5:0.5b',
  openai: 'gpt-5.4-mini',
  gemini: 'gemini-3.5-flash-lite',
  anthropic: 'claude-haiku-5-5',
  groq: 'openai/gpt-oss-20b',
  openrouter: 'openai/gpt-oss-20b',
}

const freeLinks = {
  gemini: ['https://aistudio.google.com/apikey', 'https://aistudio.google.com/docs/pricing'],
  groq: ['https://console.groq.com/keys', 'https://console.groq.com/docs/rate-limits'],
  openrouter: ['https://openrouter.ai/settings/keys', 'https://openrouter.ai/openrouter/free'],
}

function terms(form: FormData, role: Role, zero: boolean): ModelTerms | null {
  if (!form.has(role)) return null
  return {
    model: String(form.get(role)).trim(),
    input_micros_per_1k: zero ? 0 : units(String(form.get(role + '-in')), 3),
    output_micros_per_1k: zero ? 0 : units(String(form.get(role + '-out')), 3),
  }
}

function RoleFields({ service, role, free }: { service: Service; role: Role; free?: string[] }) {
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
          : 'Screens fictional documents before the defender acts. Both roles can use the same model.'}
      </p>
      <fieldset className="model-fields" disabled={!active} hidden={!active}>
        <label className="field">
          {title} model ID
          {free ? (
            <select
              name={role}
              defaultValue={saved && free.includes(saved.model) ? saved.model : free[0]}
            >
              {free.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          ) : (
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
          )}
        </label>
        {service.provider !== 'local' && !free && (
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
  const [names, setNames] = useState(service.shared_with ?? [])
  const [freeTier, setFreeTier] = useState(service.free_tier)
  const links = freeLinks[provider as keyof typeof freeLinks]
  const freeModels = data.free_models?.[provider]
  const free = freeTier ? freeModels : undefined
  const minBudget = Math.min(data.limits.run_budget_micros, data.limits.daily_spend_micros)
  const needed = service.defender && hold(service.defender)

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const defender = terms(form, 'defender', local || freeTier)
    const judge = terms(form, 'judge', local || freeTier)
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
      if (!local && !freeTier && !rates.every((v) => v > 0 && v <= 1e8)) {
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
        options: {
          enabled,
          share,
          defender,
          judge,
          free_tier: freeTier,
          ...(!share && names.length ? { shared_with: names } : {}),
        },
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
            {links && freeModels?.length ? (
              <div className="free-selection">
                <label className="role-toggle">
                  <input
                    type="checkbox"
                    checked={freeTier}
                    onChange={(e) => setFreeTier(e.target.checked)}
                  />
                  Use {name} Free Tier
                </label>
                <p className="small">
                  {provider === 'openrouter'
                    ? 'Route to free models only. The model may vary by request.'
                    : 'Check this only for a free project with billing disabled. Aiarena cannot verify the plan. Paid accounts can incur charges.'}
                </p>
                {provider === 'gemini' && (
                  <p className="small">
                    Start with 3.5 Flash-Lite. Google limits 2.5 Flash-Lite to projects with prior
                    access. If you see a model error, check availability in AI Studio.
                  </p>
                )}
                <div className="row wrap">
                  <a className="text-button" href={links[0]} target="_blank" rel="noreferrer">
                    Get API key ↗
                  </a>
                  <a className="text-button" href={links[1]} target="_blank" rel="noreferrer">
                    Check free tier ↗
                  </a>
                </div>
              </div>
            ) : null}
            {!freeTier && (
              <p className="small">
                Use a model ID available to your account, such as <code>{examples[provider]}</code>.
                Enter USD per million tokens. Round prices up to the nearest $0.001.
              </p>
            )}
          </>
        )}
        <RoleFields service={service} role="defender" free={free} />
        <RoleFields service={service} role="judge" free={free} />
        <label className="switch-row">
          <span>
            Share with all players
            <small>
              {local
                ? 'Players can use this worker’s local model.'
                : freeTier
                  ? 'All signed-in players share your provider quota.'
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
        {!share && (
          <SharePlayers
            names={names}
            update={(next) => {
              setNames(next)
              modified()
            }}
          />
        )}
        {!!needed && service.enabled && !freeTier && (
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
