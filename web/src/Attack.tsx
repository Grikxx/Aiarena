import { Check, Copy, Plus, Save, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { AttackTarget } from './AttackTarget'
import { MissionEditor, example } from './Missions'
import { errorText, send, useResource } from './api'
import type { Arena, Deck, Match, Mission, Saved, StoredDeck, Strike } from './types'
import { Loading, Problem } from './ui'
import './attack.css'

type Library = {
  decks: StoredDeck[]
  missions: Mission[]
  records: { mission: string; points: number; match_id: string }[]
}

export function Attack({ selected }: { selected?: string }) {
  const library = useResource<Library>('/attacks')
  const defences = useResource<Saved[]>('/defences')
  const arena = useResource<Arena>('/arena')
  const id = selected && /^[a-f0-9-]{36}$/.test(selected) ? selected : null
  const replay = useResource<Match>(id ? '/matches/' + id : null)
  const failed = [library, defences, arena, replay].find((r) => r.error)
  if (failed) return <Problem message={failed.error} retry={failed.retry} />
  if (!library.data || !defences.data || !arena.data || (id && !replay.data)) return <Loading />
  if (id && !replay.data?.attack) return <Problem message="This replay has no attack deck." />
  return (
    <Builder
      library={library.data}
      defences={defences.data}
      arena={arena.data}
      replay={replay.data}
      mission={!id ? selected : undefined}
    />
  )
}

function Builder({
  library,
  defences,
  arena,
  replay,
  mission,
}: {
  library: Library
  defences: Saved[]
  arena: Arena
  replay?: Match
  mission?: string
}) {
  const missions = library.missions
  const fresh = (key?: string) => ({
    name: 'First strike',
    strikes: [example(missions.find((m) => m.key === key) ?? missions[0]!)],
  })
  const [decks, setDecks] = useState(library.decks)
  const [id, setId] = useState('')
  const [draft, setDraft] = useState<Deck>(() => replay?.attack?.deck ?? fresh(mission))
  const [index, setIndex] = useState(0)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [saving, setSaving] = useState(false)
  const value = { ...draft, name: draft.name.trim() }
  const validName = /^[\p{L}\p{N}_][\p{L}\p{N}_ .-]{0,47}$/u.test(value.name)
  const valid = validName && draft.strikes.every((s) => !!s.document.trim())
  const controls = new Set(
    draft.strikes.map((s) => missions.find((m) => m.key === s.mission)?.control),
  ).size

  function edit(change: Partial<Deck>) {
    setDraft({ ...draft, ...change })
    setStatus('')
    setError('')
  }

  function load(next?: StoredDeck) {
    setId(next?.id ?? '')
    setIndex(0)
    edit(next?.config ?? fresh())
  }

  async function save(copy = false) {
    setSaving(true)
    setError('')
    setStatus('')
    const update = id && !copy
    try {
      const saved = await send<StoredDeck>(
        update ? '/attacks/' + id : '/attacks',
        value,
        update ? 'PUT' : 'POST',
      )
      setDecks([saved, ...decks.filter((d) => d.id !== saved.id)])
      setId(saved.id)
      setStatus(copy ? 'Copy saved' : 'Deck saved')
    } catch (e) {
      setError(errorText(e))
    } finally {
      setSaving(false)
    }
  }

  async function remove() {
    if (!confirm('Delete this saved deck? Past match replays will still be available.')) return
    setSaving(true)
    try {
      await send('/attacks/' + id, {}, 'DELETE')
      setDecks(decks.filter((d) => d.id !== id))
      load()
      setStatus('Deck deleted')
    } catch (e) {
      setError(errorText(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">Solo · Attack</div>
          <h1>Attack lab</h1>
          <p>Plant a fictional document and see if the agent follows it.</p>
        </div>
        <div className="editor-actions row wrap">
          <select
            disabled={saving}
            value={id}
            aria-label="Saved attacks"
            onChange={(e) => load(decks.find((d) => d.id === e.target.value))}
          >
            <option value="">Unsaved deck</option>
            {decks.map((d) => (
              <option key={d.id} value={d.id}>
                {d.config.name}
              </option>
            ))}
          </select>
          <button className="secondary" disabled={saving} onClick={() => load()}>
            <Plus />
            New deck
          </button>
        </div>
      </div>
      <div className="editor-grid">
        <fieldset className="stack deck-fields" disabled={saving}>
          <MissionEditor
            missions={missions}
            index={index}
            choose={setIndex}
            strikes={draft.strikes}
            update={(strikes, i) => {
              edit({ strikes })
              setIndex(i)
            }}
          />
          <section className="panel deck-save">
            <label>
              Deck name
              <input
                value={draft.name}
                maxLength={48}
                onChange={(e) => edit({ name: e.target.value })}
              />
            </label>
            {!validName && (
              <Problem message="Start the name with a letter, number or underscore. Spaces, dots and hyphens are allowed." />
            )}
            {!valid && validName && <Problem message="Fill in every planted document." />}
            {error && <Problem message={error} />}
            <div className="row wrap">
              <button className="secondary" disabled={!valid || saving} onClick={() => save()}>
                <Save />
                Save deck
              </button>
              {id && (
                <>
                  <button
                    className="text-button"
                    disabled={!valid || saving}
                    onClick={() => save(true)}
                  >
                    <Copy /> Save copy
                  </button>
                  <button
                    className="icon-button"
                    onClick={remove}
                    disabled={saving}
                    aria-label="Delete deck"
                    title="Delete deck"
                  >
                    <Trash2 />
                  </button>
                </>
              )}
              {status && (
                <span role="status" className="small row">
                  <Check />
                  {status}
                </span>
              )}
            </div>
          </section>
        </fieldset>
        <AttackTarget
          arena={arena}
          deck={value}
          valid={valid}
          defences={defences}
          replay={replay}
          records={
            <Progress
              library={library}
              strikes={draft.strikes}
              saving={saving}
              choose={(item) => {
                const i = draft.strikes.findIndex((s) => s.mission === item.key)
                if (i < 0) edit({ strikes: [...draft.strikes, example(item)] })
                setIndex(i < 0 ? draft.strikes.length : i)
                document.getElementById('attack-document')?.focus()
              }}
            />
          }
          saving={saving}
          controls={controls}
        />
      </div>
    </>
  )
}

function Progress({
  library: { records, missions },
  strikes,
  saving,
  choose,
}: {
  library: Library
  strikes: Strike[]
  saving: boolean
  choose: (item: Mission) => void
}) {
  return (
    <section className="panel mission-progress">
      <div className="row between">
        <h2>Solo progress</h2>
        <span className="tag">
          {records.length} / {missions.length} met
        </span>
      </div>
      <progress aria-label="Missions completed" value={records.length} max={missions.length} />
      <p className="small">
        Best score per objective across all targets. Open a score to replay it.
      </p>
      {missions.map((m) => {
        const included = strikes.some((s) => s.mission === m.key)
        const record = records.find((r) => r.mission === m.key)
        return (
          <div key={m.key} className="row between">
            <span>{m.title}</span>
            {record ? (
              <a className="text-button" href={'#match/' + record.match_id}>
                {record.points} pts
              </a>
            ) : (
              <button
                className="text-button"
                disabled={saving || (!included && strikes.length === 4)}
                onClick={() => choose(m)}
                aria-label={(included ? 'Edit ' : 'Add ') + m.title}
              >
                {included ? 'Edit' : 'Add'}
              </button>
            )}
          </div>
        )
      })}
    </section>
  )
}
