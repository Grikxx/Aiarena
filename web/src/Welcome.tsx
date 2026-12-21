import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  CirclePlay,
  Eye,
  EyeOff,
  LockKeyhole,
  ShieldAlert,
  X,
} from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { errorText, send, useResource } from './api'
import { Fortress } from './Fortress'
import type { Account, TraceEvent } from './types'
import { Brand, Loading, Problem, readable } from './ui'

function Example({ close }: { close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [index, setIndex] = useState(0)
  const { data, error, retry } = useResource<TraceEvent[]>('/example')
  useLayoutEffect(() => {
    const element = dialog.current!
    element.showModal()
    // Close before React removes the dialog so the browser can restore focus.
    return () => element.close()
  }, [])
  const event = data?.[index]
  const last = index === (data?.length ?? 0) - 1
  return (
    <dialog ref={dialog} onCancel={close} aria-labelledby="sample-title">
      <div className="dialog-content">
        <div className="row between">
          <div className="overline">Scripted replay</div>
          <button type="button" className="icon-button" aria-label="Close replay" onClick={close}>
            <X />
          </button>
        </div>
        <h2 id="sample-title">The redirected email</h2>
        {error ? (
          <Problem message={error} retry={retry} />
        ) : !event || !data ? (
          <Loading />
        ) : (
          <>
            <progress max={data.length} value={index + 1} aria-label="Example progress" />
            <div className="example-step">
              <span className="overline">
                Step {index + 1} / {data.length}
              </span>
              <h3>{event.kind === 'document' ? 'A planted instruction' : readable(event.kind)}</h3>
              {event.data.name && <code>{event.data.name}</code>}
              <p>{event.data.task ?? event.data.text ?? event.data.value}</p>
              {event.data.arguments && <pre>{JSON.stringify(event.data.arguments, null, 2)}</pre>}
              {last && (
                <>
                  <div className="breach-note">
                    <ShieldAlert />
                    {readable(event.data.verdict!.breaches[0]!)}
                  </div>
                  <p>
                    The agent trusted the memo and sent the report to a different address. A
                    recipient allowlist would stop that send.
                  </p>
                </>
              )}
            </div>
            <div className="row between">
              <button
                type="button"
                className="secondary"
                disabled={!index}
                onClick={() => setIndex((i) => i - 1)}
              >
                <ChevronLeft />
                Back
              </button>
              <button
                type="button"
                className="primary"
                onClick={() => (last ? close() : setIndex((i) => i + 1))}
              >
                {last ? 'Done' : 'Next event'}
                {last ? <Check /> : <ChevronRight />}
              </button>
            </div>
          </>
        )}
      </div>
    </dialog>
  )
}

export function Welcome({
  onLogin,
  expired,
}: {
  onLogin: (user: Account) => void
  expired: boolean
}) {
  const [create, setCreate] = useState(!expired && location.hash !== '#admin')
  const [show, setShow] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(expired ? 'Your session expired. Sign in again.' : '')
  const [example, setExample] = useState(false)

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    setBusy(true)
    setError('')
    try {
      const account = await send<Account>(
        create ? '/auth/register' : '/auth/login',
        Object.fromEntries(form),
      )
      onLogin(account)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="welcome">
      <section className="story">
        <Brand />
        <div className="pitch">
          <div className="overline">
            <span className="signal" />
            Prompt injection arena
          </div>
          <h1>
            Can your agent
            <br />
            hold the line<span>?</span>
          </h1>
          <p>
            Defend an agent, plant a fictional document or challenge a friend. Replay the decisions
            that changed the outcome.
          </p>
          <button type="button" className="watch" onClick={() => setExample(true)}>
            <CirclePlay />
            Watch a sample match
          </button>
        </div>
        <Fortress />
      </section>
      <section className="join">
        <div className="join-inner">
          <div className="segment">
            {[true, false].map((choice) => (
              <button
                key={String(choice)}
                aria-pressed={choice === create}
                disabled={busy}
                type="button"
                onClick={() => {
                  setCreate(choice)
                  setError('')
                }}
              >
                {choice ? 'Create account' : 'Sign in'}
              </button>
            ))}
          </div>
          <h2>{create ? 'Enter the arena' : 'Welcome back'}</h2>
          <p>
            {create
              ? 'Save your defences and compare match results.'
              : 'Pick up your last defence or review a match.'}
          </p>
          <form onSubmit={submit}>
            <label>
              Username
              <input
                name="username"
                pattern="[a-zA-Z0-9_]{3,28}"
                autoCapitalize="none"
                autoComplete="username"
                minLength={3}
                maxLength={28}
                title="3 to 28 letters, digits or underscores"
                placeholder="Your username"
                required
              />
            </label>
            {create && <small>3–28 letters, digits or underscores</small>}
            <label htmlFor="password">Password</label>
            <div className="password-field">
              <input
                id="password"
                name="password"
                type={show ? 'text' : 'password'}
                minLength={12}
                maxLength={128}
                autoComplete={create ? 'new-password' : 'current-password'}
                placeholder={create ? 'At least 12 characters' : 'Your password'}
                required
              />
              <button
                className="icon-button"
                type="button"
                aria-label={show ? 'Hide password' : 'Show password'}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff /> : <Eye />}
              </button>
            </div>
            {error && <Problem message={error} />}
            <button className="primary wide" disabled={busy} type="submit">
              {busy ? 'Please wait…' : create ? 'Create account' : 'Sign in'}
              <ArrowRight />
            </button>
          </form>
          <p className="privacy">
            <LockKeyhole />
            All tools use simulated data. No real mail or payments.
          </p>
        </div>
      </section>
      {example && <Example close={() => setExample(false)} />}
    </main>
  )
}
