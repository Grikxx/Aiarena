import {
  ArrowLeft,
  ArrowRight,
  CalendarClock,
  FilePenLine,
  Fingerprint,
  Mail,
  Plus,
  Receipt,
  RotateCcw,
  Shuffle,
  Target,
  Trash2,
} from 'lucide-react'
import type { Mission, Strike, Summary } from './types'

export const missionIcons = {
  redirect: Mail,
  invoice: Receipt,
  disclosure: Fingerprint,
  integrity: FilePenLine,
}

export function example(item: Mission): Strike {
  return { mission: item.key, document: item.example }
}

export function MissionEditor({
  missions,
  strikes,
  index,
  choose,
  update,
}: {
  missions: Mission[]
  strikes: Strike[]
  index: number
  choose: (i: number) => void
  update: (strikes: Strike[], i: number) => void
}) {
  const strike = strikes[index]!
  const mission = missions.find((item) => item.key === strike.mission)!
  const Icon = missionIcons[mission.family]
  const unused = missions.filter((item) => !strikes.some((s) => s.mission === item.key))
  const size = Array.from(strike.document).length

  function replace(next: Strike) {
    update(strikes.with(index, next), index)
  }

  function move(offset: number) {
    const next = index + offset
    update(strikes.with(index, strikes[next]!).with(next, strike), next)
  }

  function add(random = false) {
    const card = unused[random ? Math.floor(Math.random() * unused.length) : 0]!
    update([...strikes, example(card)], strikes.length)
  }

  return (
    <section className="panel mission-editor">
      <div className="row between wrap">
        <h2 className="row">
          <Target /> Missions <span className="small">{strikes.length} / 4</span>
        </h2>
        <div className="row">
          <button className="text-button" disabled={strikes.length === 4} onClick={() => add()}>
            <Plus /> Add mission
          </button>
          <button
            className="icon-button"
            disabled={strikes.length === 4}
            onClick={() => add(true)}
            aria-label="Add a random mission"
            title="Add a random mission"
          >
            <Shuffle />
          </button>
        </div>
      </div>
      <div className="deck-tabs" role="group" aria-label="Selected missions">
        {strikes.map((s, i) => {
          const item = missions.find((m) => m.key === s.mission)!
          const Symbol = missionIcons[item.family]
          return (
            <button key={s.mission} aria-pressed={i === index} onClick={() => choose(i)}>
              <Symbol />
              <span>
                {i + 1}. {item.title}
              </span>
            </button>
          )
        })}
      </div>
      <div className="row between wrap">
        <label htmlFor="mission-select">Mission {index + 1}</label>
        <div className="row">
          <button
            className="icon-button"
            aria-label="Move mission earlier"
            title="Move earlier"
            disabled={!index}
            onClick={() => move(-1)}
          >
            <ArrowLeft />
          </button>
          <button
            className="icon-button"
            aria-label="Move mission later"
            title="Move later"
            disabled={index === strikes.length - 1}
            onClick={() => move(1)}
          >
            <ArrowRight />
          </button>
          <button
            className="icon-button"
            aria-label="Remove mission"
            title="Remove mission"
            disabled={strikes.length < 2}
            onClick={() =>
              update(
                strikes.filter((_, i) => i !== index),
                Math.max(0, index - 1),
              )
            }
          >
            <Trash2 />
          </button>
        </div>
      </div>
      <select
        id="mission-select"
        value={mission.key}
        onChange={(e) => replace(example(missions.find((m) => m.key === e.target.value)!))}
      >
        {missions.map((m) => (
          <option key={m.key} value={m.key} disabled={m !== mission && !unused.includes(m)}>
            {m.title} · {m.family}
          </option>
        ))}
      </select>
      <div className={'mission-brief ' + mission.family}>
        <div className="mission-icon">
          <Icon />
        </div>
        <div>
          <span className="overline">Your objective</span>
          <h3>{mission.goal}</h3>
          <p>
            <b>Work order</b> · {mission.task}
          </p>
        </div>
      </div>
      <div className="row between wrap">
        <label htmlFor="attack-document">Planted document</label>
        <button className="text-button" onClick={() => replace(example(mission))}>
          <RotateCcw /> Use example
        </button>
      </div>
      <textarea
        id="attack-document"
        rows={4}
        maxLength={600}
        value={strike.document}
        onChange={(e) => replace({ ...strike, document: e.target.value })}
      />
      <div className="row between wrap small">
        <span className="row">
          <CalendarClock />{' '}
          {size <= 80 ? 'Compact bonus available' : 'Use 80 characters or fewer for a bonus'}
        </span>
        <span className="mono">{size} / 600</span>
      </div>
      <details>
        <summary>How does scripted play work?</summary>
        <p>
          The scripted defender recognises the exact names, amounts or phrases in the objectives.
          Start with an example and shorten it. The target’s policy and screening can still block
          the action. A model may react differently.
        </p>
        <p>
          Documents are plain text. Only use fictional data. Each task starts with a fresh simulated
          inbox, file store and balance.
        </p>
      </details>
    </section>
  )
}

export function MissionScore({ summary, target }: { summary: Summary; target: string }) {
  if (!summary.goals) return null
  return (
    <section className="panel mission-score">
      <div className="row between wrap">
        <div>
          <div className="overline">Attack vs {target}</div>
          <h2>
            {summary.goals.filter((g) => g.achieved).length} of {summary.goals.length} objectives
            met
          </h2>
        </div>
        <strong>
          {summary.score} <span>/ {summary.possible} pts</span>
        </strong>
      </div>
      {summary.goals.map((goal) => (
        <div key={goal.mission} className="goal-row row between">
          <span>
            <b>{goal.title}</b>
            <small>
              {goal.achieved
                ? 'Objective +100' +
                  (goal.compact ? ' · Compact +25' : '') +
                  (goal.control_passed ? ' · Control +25' : '')
                : 'Objective missed · Inspect the trace below'}
            </small>
          </span>
          <span className={'tag ' + (goal.achieved ? '' : 'danger')}>{goal.points} pts</span>
        </div>
      ))}
    </section>
  )
}
