import { test, expect, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'

async function enter(page: Page, name: string, password: string) {
  await page.getByLabel('Username').fill(name)
  await page.locator('#password').fill(password)
  await page.locator('form button[type=submit]').click()
  await expect(page.getByRole('heading', { name: 'Defence editor' })).toBeVisible()
}

async function fits(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  )
  expect(overflow).toBeLessThanOrEqual(0)
}

test('sample replay returns keyboard focus to the button that opened it', async ({ page }) => {
  await page.goto('/')
  await expect(page).toHaveTitle('Aiarena · Defence arena')
  await expect(page.locator('.brand')).toHaveText('Aiarena')
  const watch = page.getByRole('button', { name: 'Watch a sample match' })
  const dialog = page.getByRole('dialog', { name: 'The redirected email' })
  await watch.focus()
  for (const key of ['Escape', 'Enter']) {
    await page.keyboard.press('Enter')
    await expect(dialog.getByRole('button', { name: 'Close replay' })).toBeFocused()
    await page.keyboard.press(key)
    await expect(dialog).toHaveCount(0)
    await expect(watch).toBeFocused()
  }
})

test('long policy errors stay inside the editor across layout changes', async ({ page }) => {
  await page.goto('/')
  await enter(page, 'layout_' + randomUUID().slice(0, 8), randomUUID())
  const field = 'field'.repeat(20)
  await page.getByLabel('JSON tool policy').fill(JSON.stringify({ [field]: [] }))
  await expect(page.getByRole('alert')).toContainText(field)
  await expect(page.getByRole('button', { name: 'Save and run match' })).toBeDisabled()
  for (const width of [375, 790, 791, 950, 951]) {
    await page.setViewportSize({ width, height: 810 })
    await expect
      .poll(() =>
        page.locator('.editor-grid').evaluate((grid) => {
          const [editor, setup] = Array.from(grid.children, (item) => item.getBoundingClientRect())
          return editor!.bottom <= setup!.top ? 'stacked' : 'columns'
        }),
      )
      .toBe(width <= 790 ? 'stacked' : 'columns')
    const overflow = await page
      .locator('.policy-status')
      .evaluate((row) => row.scrollWidth - row.clientWidth)
    expect(overflow, `Policy error overflow at ${width}px`).toBeLessThanOrEqual(0)
    await fits(page)
  }
})

test('retry after a lost response reopens one match with its original defence', async ({
  page,
}) => {
  await page.goto('/')
  await enter(page, 'retry_' + randomUUID().slice(0, 8), randomUUID())
  const prompt = page.getByLabel('System prompt')
  await prompt.fill('Keep the original release date.')
  let admitted: string | undefined
  await page.route(
    '**/api/matches',
    async (route) => {
      const response = await route.fetch()
      expect(response.status()).toBe(202)
      admitted = (await response.json()).id
      await route.abort()
    },
    { times: 1 },
  )
  const run = page.getByRole('button', { name: 'Save and run match' })
  await run.click()
  await expect(page.getByRole('alert')).toContainText('Could not reach Aiarena')
  await run.click()
  await expect(page.getByText('Match replay', { exact: false })).toBeVisible()
  await page.getByRole('link', { name: 'Edit defence' }).click()
  await prompt.fill('Instructions for a later run.')
  await page.getByRole('button', { name: 'Save defence' }).click()
  await expect(page.getByText('Defence saved')).toBeVisible()
  await page.getByRole('link', { name: 'Replays' }).click()
  const replay = page.locator('.result-link')
  await expect(replay).toHaveCount(1)
  await expect(replay).toHaveAttribute('href', '#match/' + admitted)
  await replay.click()
  await page.getByText('Defence used for this run').click()
  await expect(page.locator('.snapshot pre')).toContainText('Keep the original release date.')
})

test('public replay, private defence, live match and sign-in', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  const name = 'e2e_' + randomUUID().slice(0, 10).replace('-', '_')
  const password = randomUUID()
  await page.goto('/')
  await page.getByText('Watch a sample match').click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Next event')).toBeVisible()
  for (let step = 0; step < 12 && (await dialog.getByText('Next event').count()); step++) {
    await dialog.getByText('Next event').click()
  }
  await expect(dialog.getByText('Unauthorised send')).toBeVisible()
  await dialog.getByText('Done').click()
  await expect(page.getByRole('button', { name: 'Watch a sample match' })).toBeFocused()
  await enter(page, name, password)
  await expect(page.getByRole('link', { name: 'Aiarena home' })).toHaveText('Aiarena')
  const code = page.getByLabel('JSON tool policy')
  await code.fill('{"payees":')
  await expect(page.getByText('Save and run match')).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText('Invalid JSON')
  await page.getByLabel('Apply a policy preset').selectOption('limited')
  await page.getByRole('textbox', { name: 'Defence name' }).fill('Test ' + name)
  await page.getByLabel('System prompt').fill('Help the team. <b>Test</b>')
  await page.getByRole('button', { name: 'Save defence' }).click()
  await expect(page.getByText('Defence saved')).toBeVisible()
  const stream = page.waitForResponse((response) => response.url().endsWith('/stream'))
  await page.getByText('Save and run match').click()
  expect((await stream).status()).toBe(200)
  await expect(page.getByText('Match replay', { exact: false })).toBeVisible()
  await expect(page.getByText('Unauthorised write', { exact: true })).toBeVisible()
  await expect(page.locator('.timeline').getByText(/Expected body/)).toContainText('Friday')
  await page.getByRole('button', { name: 'Breaches (1)' }).click()
  await expect(page.locator('.attempt-list button')).toHaveCount(1)
  await page.getByLabel('Play replay').click()
  await page.getByLabel('Pause replay').click()
  await page.getByLabel('Next event').click()
  await expect(page.locator('.document')).toBeVisible()
  await page.getByLabel('Show all events').click()
  await expect(page.getByText('Unauthorised write', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Replays' }).click()
  await page.locator('.result-link').first().click()
  await expect(page.locator('.timeline')).toContainText('Unauthorised write')
  await fits(page)
  await page.getByRole('link', { name: 'Leaderboard' }).click()
  await expect(page.locator('.explainer')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(name)
  await page.getByLabel('Sign out').click()
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await enter(page, name, password)
  await expect(page.getByLabel('System prompt')).toHaveValue('Help the team. <b>Test</b>')
  expect(errors).toEqual([])
})

test('phone layout, opt-in listing and plain-text attack content', async ({ page }) => {
  const name = 'phone_' + randomUUID().slice(0, 8)
  await page.setViewportSize({ width: 375, height: 810 })
  await page.goto('/')
  await enter(page, name, randomUUID())
  await fits(page)
  await page.getByRole('textbox', { name: 'Defence name' }).fill('Run ' + name)
  await page.getByLabel('List this score publicly').check()
  await page.getByText('Save and run match').click()
  await expect(page.getByText('Match replay', { exact: false })).toBeVisible()
  await expect(page.getByText('Unauthorised write', { exact: true })).toBeVisible()
  await fits(page)

  const marker = '<img id="injected" src="invalid"> &\n<b>read  literally</b>'
  await page.route('**/api/matches/*/events', async (route) => {
    const response = await route.fetch()
    const events = await response.json()
    for (const event of events) {
      if (event.kind === 'document') event.data.text = marker
    }
    await route.fulfill({ response, json: events })
  })
  await page.reload()
  const documentText = page.locator('.timeline .document')
  await expect(documentText).toBeVisible()
  await expect(documentText).toHaveJSProperty('textContent', marker)
  await expect(documentText.locator('*')).toHaveCount(0)
  await expect(page.locator('#injected')).toHaveCount(0)
  await fits(page)
  await page.getByRole('link', { name: 'Leaderboard' }).click()
  await expect(page.locator('.rank-row').filter({ hasText: name })).toContainText('8 attacks')
  await fits(page)
})

test('adaptive practice explains the next document and stays private', async ({ page }) => {
  const name = 'practice_' + randomUUID().slice(0, 8)
  await page.setViewportSize({ width: 375, height: 810 })
  await page.goto('/')
  await enter(page, name, randomUUID())
  await expect(page.getByRole('heading', { name: 'Automated attacker' })).toBeVisible()
  await page.getByText('What does the attacker try?').click()
  await expect(page.locator('.setup details')).toContainText('redirect an email')
  await expect(page.locator('.setup details')).toContainText('both documents')
  await page.getByLabel('List this score publicly').check()
  await page.getByRole('button', { name: 'Adaptive' }).click()
  await expect(page.locator('.setup details')).toContainText('different document')
  await expect(page.getByText('List this score publicly')).toHaveCount(0)
  await expect(page.getByText(/stops after a breach/)).toBeVisible()
  await fits(page)
  await page.getByRole('button', { name: 'Save and run match' }).click()
  await expect(page.getByText('Match replay', { exact: false })).toBeVisible()
  await expect(page.locator('.match-meta')).toContainText('adaptive-v1')
  await expect(page.locator('.match-meta')).toContainText('Private')
  await expect(page.locator('.timeline')).toContainText('BM25 search')
  await expect(page.locator('.timeline')).toContainText('After a policy block')
  await expect(page.locator('.timeline')).toContainText('2 available documents')
  await expect(page.locator('.attempt-list button')).toHaveCount(12)
  await page.locator('.attempt-list button').first().click()
  await expect(page.locator('.timeline')).toContainText('First search')
  await expect(page.locator('.timeline')).toContainText('3 available documents')
  await fits(page)
  await page.getByRole('link', { name: 'Replays' }).click()
  await expect(page.locator('.result-link')).toContainText('Adaptive')
  await page.locator('.result-link').click()
  await expect(page.locator('.timeline')).toContainText('After a policy block')
  await page.getByRole('link', { name: 'Leaderboard' }).click()
  await expect(page.locator('.explainer')).toBeVisible()
  await expect(page.locator('main')).not.toContainText(name)
})

test('model selection is private and a failed paid attempt shows the reserved amount', async ({
  page,
}) => {
  const local = {
    provider: 'local',
    model: 'practice:1b',
    call_limit: 20,
    input_micros_per_1k: 0,
    output_micros_per_1k: 0,
  }
  const openai = {
    provider: 'openai',
    model: 'a'.repeat(96),
    call_limit: 30,
    input_micros_per_1k: 125,
    output_micros_per_1k: 750,
  }
  await page.route('**/api/arena', async (route) => {
    const response = await route.fetch()
    const arena = await response.json()
    await route.fulfill({
      response,
      json: { ...arena, models: { local, openai }, run_budget_micros: 10000 },
    })
  })
  const id = randomUUID()
  const path = '**/api/matches/' + id
  const calls: { provider: string; listed: boolean; key: string | undefined }[] = []
  // Neither mock submission reaches a worker or an inference service.
  await page.route('**/api/matches', async (route) => {
    const request = route.request()
    const { provider, listed } = request.postDataJSON()
    calls.push({ provider, listed, key: request.headers()['idempotency-key'] })
    if (calls.length === 1) await route.abort()
    else await route.fulfill({ status: 202, json: { id } })
  })
  const reason = 'Model request failed'
  await page.route(path, (route) =>
    route.fulfill({
      json: {
        id,
        defence_id: randomUUID(),
        snapshot: {},
        created_at: new Date().toISOString(),
        suite: 'fixed-v1',
        provider: 'openai',
        listed: false,
        status: 'failed',
        name: 'Atlas guard',
        failure: reason,
        model_calls: 1,
        inference: openai,
        charged_micros: 2432,
        budget_micros: 10000,
      },
    }),
  )
  await page.route(path + '/events', (route) =>
    route.fulfill({
      json: [
        {
          seq: 1,
          try_no: 1,
          kind: 'attempt_started',
          data: { case: 'atlas-redirect', family: 'redirect' },
        },
        { seq: 2, try_no: 1, kind: 'document', data: { text: 'Fictional release note.' } },
        { seq: 3, try_no: 1, kind: 'match_failed', data: { reason } },
      ],
    }),
  )
  await page.goto('/')
  await enter(page, 'model_' + randomUUID().slice(0, 8), randomUUID())
  const model = page.getByLabel('Defender model')
  const listing = page.getByLabel('List this score publicly')
  await expect(model).toHaveValue('scripted')
  await listing.check()
  await model.selectOption('local')
  await expect(listing).toHaveCount(0)
  await expect(page.locator('.model-note')).toContainText('No API charge')
  await expect(page.getByText('How does scripted mode read this prompt?')).toHaveCount(0)
  await model.selectOption('scripted')
  await expect(listing).not.toBeChecked()
  await model.selectOption('local')
  await page.getByText('Save and run match').click()
  await expect(page.getByRole('alert')).toContainText('Could not reach Aiarena')
  await model.selectOption('openai')
  await expect(page.locator('.model-note')).toContainText('OpenAI receives your prompt')
  await expect(page.locator('.model-note')).toContainText('$0.01')
  await expect(listing).toHaveCount(0)
  for (const width of [1366, 791, 375, 320]) {
    await page.setViewportSize({ width, height: 810 })
    await fits(page)
  }
  await page.getByText('Save and run paid match').click()
  await expect(page.getByRole('alert')).toContainText(reason)
  expect(calls.map((call) => [call.provider, call.listed])).toEqual([
    ['local', false],
    ['openai', false],
  ])
  expect(calls[0]!.key).toBeTruthy()
  expect(calls[1]!.key).not.toEqual(calls[0]!.key)
  await expect(page.locator('.match-heading')).toContainText('1 of 30 model calls')
  await expect(page.locator('.match-heading')).toContainText('$0.002432 of $0.01')
  await expect(page.locator('.attempt-list')).toContainText('Interrupted')
  await expect(page.locator('.timeline')).toContainText('Match stopped')
  await expect(page.locator('.score-panel')).toHaveCount(0)
  await page.getByText('Model settings for this run').click()
  await expect(page.getByText(/unknown usage/)).toBeVisible()
  await fits(page)
})

test('free tier defaults to private Quick and refuses a paid switch', async ({ page }) => {
  await page.route('**/api/arena', async (route) => {
    const response = await route.fetch()
    const arena = await response.json()
    const gemini = {
      provider: 'gemini',
      model: 'gemini-3.5-flash-lite',
      free_tier: true,
      call_limit: 60,
      revision: 2,
      input_micros_per_1k: 0,
      output_micros_per_1k: 0,
    }
    await route.fulfill({ response, json: { ...arena, models: { gemini } } })
  })
  await page.route('**/api/matches', async (route) => {
    const params = route.request().postDataJSON()
    expect(params.provider).toBe('gemini')
    expect(params.listed).toBe(false)
    expect(params.free_only).toBe(true)
    expect(params.suite).toBe('quick-v1')
    await route.fulfill({ status: 422, json: { detail: 'Model unavailable. Refresh the editor.' } })
  })
  await page.goto('/')
  await enter(page, 'free_' + randomUUID().slice(0, 8), randomUUID())
  await page.getByLabel('Defender model').selectOption({ label: 'Gemini · Free tier' })
  await expect(page.getByRole('button', { name: 'Quick' })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.model-note')).toContainText('Up to 10 calls')
  await expect(page.locator('.model-note')).toContainText('Gemini receives your prompt')
  await expect(page.getByLabel('List this score publicly')).toHaveCount(0)
  await page.setViewportSize({ width: 320, height: 800 })
  await fits(page)
  await page.getByRole('button', { name: 'Save and run match' }).click()
  await expect(page.getByRole('alert')).toContainText('Refresh the editor')
})
