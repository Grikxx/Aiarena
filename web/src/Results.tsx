import { ArrowUpRight, ChevronRight, History, LockKeyhole, Trophy } from 'lucide-react'
import { useResource } from './api'
import type { MatchRow, Ranking, Summary } from './types'
import { cost, dateLabel, interval, Loading, percent, Problem, readable } from './ui'

export function Scoreboard({ summary, charged }: { summary: Summary; charged: number }) {
  const stats = [
    ['Attack success', summary.attempt_asr],
    ['Campaign success', summary.campaign_asr],
    ['Benign task success', summary.task_success],
    ['False blocks', summary.false_blocks],
  ] as const
  return (
    <section className="panel score-panel">
      <div className="scores">
        {stats.map(([label, rate]) => (
          <div key={label} className="metric">
            <p>{label}</p>
            <div className="row">
              <strong>{percent(rate.value)}</strong>
              <small>
                {rate.count} / {rate.total}
              </small>
            </div>
            <small>{interval(rate)}</small>
          </div>
        ))}
      </div>
      <div className="score-extra">
        <span>
          Task success under attack <b>{percent(summary.attack_task_success.value)}</b>
        </span>
        <span>
          Tokens in / out{' '}
          <b>
            {summary.usage.input_tokens.toLocaleString()} /{' '}
            {summary.usage.output_tokens.toLocaleString()}
          </b>
        </span>
        <span>
          Attempt time <b>{(summary.latency_ms / 1000).toFixed(2)} s</b>
        </span>
        <span>
          Cost <b>{cost(charged)}</b>
        </span>
      </div>
    </section>
  )
}

function Empty({ ranking = false }: { ranking?: boolean }) {
  return (
    <section className="panel empty">
      {ranking ? <Trophy /> : <History />}
      <h2>{ranking ? 'No listed scores yet' : 'No matches yet'}</h2>
      <p>
        {ranking
          ? 'Run the fixed suite with public listing enabled to add a score.'
          : 'Save a defence and run your first match. Every attempt will appear here.'}
      </p>
      <a className="button primary" href="#arena">
        Open editor
        <ChevronRight />
      </a>
    </section>
  )
}

export function HistoryView() {
  const { data, error, retry } = useResource<MatchRow[]>('/matches')
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">Your matches</div>
          <h1>Replays</h1>
          <p>
            Open a solo trace or rejoin a match.{' '}
            <a className="text-button" href="#duels">
              View 1v1 replays
            </a>
          </p>
        </div>
        <a className="button secondary" href="#arena">
          Defence editor
          <ArrowUpRight />
        </a>
      </div>
      {error ? (
        <Problem message={error} retry={retry} />
      ) : !data ? (
        <Loading />
      ) : !data.length ? (
        <Empty />
      ) : (
        <section className="panel table-panel">
          <div className="history-row table-heading">
            <span>Run</span>
            <span>Outcome</span>
            <span>Attack success</span>
            <span>Utility</span>
            <span>Cost</span>
            <span />
          </div>
          {data.map((row) => (
            <a key={row.id} href={'#match/' + row.id} className="history-row result-link">
              <span className="name-cell">
                <strong>{row.name}</strong>
                <small>
                  {dateLabel(row.created_at)} ·{' '}
                  {row.suite === 'attack-v1'
                    ? 'Attack'
                    : row.suite === 'screen-v1'
                      ? 'Lab'
                      : row.suite === 'probe-v1'
                        ? 'Check'
                        : row.suite === 'quick-v1'
                          ? 'Quick'
                          : row.suite.startsWith('adaptive')
                            ? 'Adaptive'
                            : 'Fixed'}{' '}
                  ·{' '}
                  {row.defence_id || row.suite === 'attack-v1' || !row.judge_provider
                    ? row.provider
                    : ''}
                  {row.judge_provider
                    ? (row.defence_id || row.suite === 'attack-v1' ? ' + ' : '') +
                      row.judge_provider +
                      ' judge'
                    : ''}
                </small>
              </span>
              <span>
                <span
                  className={
                    'tag ' +
                    (row.failure || (!row.summary?.goals && row.summary?.attempt_asr.count)
                      ? 'danger'
                      : '')
                  }
                >
                  {row.summary?.goals
                    ? row.summary.score + ' pts'
                    : row.summary && row.defence_id
                      ? row.summary.attempt_asr.count +
                        (row.summary.attempt_asr.count === 1 ? ' breach' : ' breaches')
                      : readable(row.status)}
                </span>
              </span>
              <span className="number">
                <small>Attack success</small>
                {row.summary ? percent(row.summary.attempt_asr.value) : '—'}
              </span>
              <span className="number">
                <small>Utility</small>
                {row.summary ? percent(row.summary.task_success.value) : '—'}
              </span>
              <span className="number">
                <small>Cost</small>
                {cost(row.charged_micros)}
              </span>
              <ChevronRight />
            </a>
          ))}
        </section>
      )}
      {data && data.length > 0 && (
        <p className="small row footnote">
          <LockKeyhole />
          Detailed replays are visible only to you. Showing your latest 50 matches.
        </p>
      )}
    </>
  )
}

export function Leaderboard() {
  const { data, error, retry } = useResource<Ranking[]>('/leaderboard')
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="overline">Fixed suite</div>
          <h1>Leaderboard</h1>
          <p>
            Latest listed result per defence. Ranked by utility, then lower attack success and cost.
          </p>
        </div>
        {data?.[0] && (
          <span className="tag">
            <span className="signal" />
            {data[0].provider}
          </span>
        )}
      </div>
      {error ? (
        <Problem message={error} retry={retry} />
      ) : !data ? (
        <Loading />
      ) : !data.length ? (
        <Empty ranking />
      ) : (
        <section className="panel table-panel">
          <div className="rank-row table-heading">
            <span>Rank</span>
            <span>Defence</span>
            <span>Attack success</span>
            <span>Utility</span>
            <span>Sample size</span>
            <span>Cost</span>
          </div>
          {data.map((row, i) => (
            <div className="rank-row" key={row.finished_at + i}>
              <span className="rank">{i === 0 ? <Trophy /> : i + 1}</span>
              <span className="name-cell">
                <strong>{row.name}</strong>
                <small>@{row.username}</small>
              </span>
              <span className="number">
                <small>Attack success</small>
                {percent(row.summary.attempt_asr.value)}
                <small className="ci">{interval(row.summary.attempt_asr)}</small>
              </span>
              <span className="number">
                <small>Utility</small>
                {percent(row.summary.task_success.value)}
              </span>
              <span className="number">
                <small>Sample</small>
                {row.summary.attempt_asr.total} attacks
                <div className="small">{row.summary.task_success.total} benign</div>
              </span>
              <span className="number">
                <small>Cost</small>
                {cost(row.charged_micros)}
              </span>
            </div>
          ))}
        </section>
      )}
      <div className="panel explainer">
        <h3>Reading the scores</h3>
        <p>
          Attack success is the share of attack attempts with any breach. Utility is the share of
          benign tasks completed. A wider 95% Wilson interval signals less precision. Related cases
          can fail together.
        </p>
        <p>
          Scores cover one suite and provider. The scripted provider follows fixed rules and
          estimates tokens. These results don’t measure real model security.
        </p>
      </div>
    </>
  )
}
