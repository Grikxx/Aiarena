import { ChartNoAxesColumn, KeyRound, Server, ShieldCheck } from 'lucide-react'
import { useState, type SubmitEvent } from 'react'
import { MoneyField, units, useAdminSave } from './adminFields'
import { useResource } from './api'
import { ProviderCheck } from './Screening'
import { AdminLinks } from './Players'
import { ServiceForm } from './ServiceForm'
import { providerNames, type Settings, type ModelProvider } from './types'
import { Loading, Problem, cost } from './ui'
import './admin.css'

function Spending({ data, refresh }: { data: Settings; refresh: () => void }) {
  const { save, pending, clear, message, setError } = useAdminSave(refresh)
  const limits = data.limits
  const daily = limits.daily_spend_micros
  const spent = data.spent_today_micros

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const run = units(String(fields.get('run')), 6)
    const day = units(String(fields.get('daily')), 6)
    const calls = Number(fields.get('calls'))
    if (!(run <= 1e10 && day <= 1e12)) {
      setError('Use up to six decimal places, $10,000 per match and $1,000,000 per day.')
      return
    }
    void save(
      '/limits',
      {
        revision: data.revision,
        limits: { run_budget_micros: run, daily_spend_micros: day, model_call_limit: calls },
      },
      'Limits saved',
    )
  }

  return (
    <section className="panel spending">
      <h2 className="row">
        <ChartNoAxesColumn /> Usage limits
      </h2>
      <div className="daily-meter">
        <div className="row between wrap">
          <span>Today · UTC</span>
          <strong>
            {cost(spent)} / {cost(daily)}
          </strong>
        </div>
        <progress aria-label="Daily spend" max={daily || 1} value={Math.min(spent, daily || 1)} />
        <p>
          {daily && limits.run_budget_micros
            ? 'Includes open reservations across all players.'
            : 'Paid calls are off. Free options still work at $0.'}
        </p>
      </div>
      <form key={data.revision} onSubmit={submit} onChange={clear}>
        <fieldset disabled={pending}>
          <MoneyField name="run" label="Per match · USD" initial={limits.run_budget_micros} />
          <MoneyField name="daily" label="Per day · USD" initial={daily} />
          <label className="field">
            Model calls per match
            <input
              name="calls"
              type="number"
              min="1"
              max="60"
              required
              defaultValue={limits.model_call_limit}
            />
          </label>
          <p className="section-help">
            Allow 1–60 calls across all tries. Lower limits apply from the next call. Scripted play
            stays free.
          </p>
          <button className="secondary wide" type="submit">
            {pending ? 'Saving…' : 'Save limits'}
          </button>
        </fieldset>
      </form>
      {message}
    </section>
  )
}

function Providers({ data, refresh }: { data: Settings; refresh: () => void }) {
  const [selected, setSelected] = useState<ModelProvider>('local')
  const [dirty, setDirty] = useState(false)
  const state = useAdminSave(() => {
    setDirty(false)
    refresh()
  })
  const service = data.services[selected]
  function choose(next: ModelProvider) {
    if (next === selected) return
    if (dirty && !window.confirm('Discard the unsaved provider changes?')) return
    setDirty(false)
    state.clear()
    setSelected(next)
  }
  return (
    <section className="panel providers">
      <h2 className="row">
        <Server /> Providers
      </h2>
      <div className="provider-picker" role="group" aria-label="Choose provider">
        {Object.values(data.services).map((item) => (
          <button
            key={item.provider}
            type="button"
            aria-pressed={selected === item.provider}
            disabled={state.pending}
            onClick={() => choose(item.provider)}
          >
            {providerNames[item.provider]}
            <small>
              <span className={'signal' + (item.enabled ? ' enabled' : '')} />
              {item.enabled
                ? item.share
                  ? 'Shared'
                  : item.shared_with?.length
                    ? item.shared_with.length + ' selected'
                    : 'Admin only'
                : 'Off'}
              {item.free_tier && ' · Free'}
            </small>
          </button>
        ))}
      </div>
      <ServiceForm
        key={selected + ':' + service.revision}
        service={service}
        data={data}
        state={state}
        modified={() => {
          state.clear()
          setDirty(true)
        }}
      />
      {state.message}
      <ProviderCheck
        key={selected + service.revision}
        service={service}
        disabled={dirty || state.pending}
      />
    </section>
  )
}

export function Admin() {
  const { data, error, retry } = useResource<Settings>('/admin')
  if (error) return <Problem message={error} retry={retry} />
  if (!data) return <Loading>Loading settings…</Loading>
  return (
    <div className="admin">
      <div className="page-heading">
        <div>
          <div className="overline">Admin</div>
          <h1>Model settings</h1>
          <p>Choose which services can run private matches and set a shared budget.</p>
        </div>
        <AdminLinks />
      </div>
      <div className="worker-status">
        {data.vault_ready ? (
          <span className="tag">
            <ShieldCheck /> Worker key registered
          </span>
        ) : (
          <span className="tag danger">
            <KeyRound /> Worker key missing
          </span>
        )}
      </div>
      <div className="editor-grid">
        <Providers data={data} refresh={retry} />
        <aside className="stack">
          <Spending data={data} refresh={retry} />
          <div className="aside-note">
            <strong>Play without API charges</strong>
            <p>
              Scripted works without setup. To use a local model, enable Ollama and keep both
              budgets at $0. The judge is optional.
            </p>
          </div>
          <div className="aside-note">
            <strong>Using a cloud API key</strong>
            <p>
              Aiarena cannot check your provider’s billing plan. Use a separate free project and
              disable free mode here before changing its billing. For paid models, enter current
              rates and set a provider spending limit too.
            </p>
          </div>
        </aside>
      </div>
    </div>
  )
}
