import { expect, mock } from 'claude-code/testing'
import { test } from './testkit'
import type { Engine } from 'claude-code/testing'

// "Beside only" (on by default): seated inline above the prompt, the pane draws one row saying why instead of the list
const mountAt = ($: Engine, placement: 'dock' | 'inline', isFullscreen = true) =>
  $.ui.mount({
    plugin: 'prompt-toc',
    surface: 'terminal',
    component: 'Pane',
    requestId: 'prompt-toc',
    props: { title: 'prompt-toc', isFocused: false, bodyColumns: 200, placement },
    viewport: { columns: 100, rows: 40, isFullscreen },
  } as never)

const prompt = ($: Engine, uuid: string, text: string) =>
  $.session.append({
    door: 'prompt',
    origin: { kind: 'composer' },
    uuid,
    message: { type: 'user', role: 'user', content: [{ type: 'text', text }] },
  } as never)

test('inline on a narrow fullscreen terminal: one row asking to widen it, no list', async ($, on) => {
  mock.session(on)
  await prompt($, 'u1', 'listed prompt')
  const ui = await mountAt($, 'inline')
  expect(await ui.find({ type: 'Text', text: /Widen to 110\+ columns/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /listed prompt/ })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: 'settings-toggle' })).toBeUndefined()
})

test('inline off fullscreen: the row names the fullscreen switch', async ($, on) => {
  mock.session(on)
  await prompt($, 'u1', 'listed prompt')
  const ui = await mountAt($, 'inline', false)
  expect(await ui.find({ type: 'Text', text: /CLAUDE_CODE_NO_FLICKER=1/ })).toBeDefined()
})

test('docked beside the transcript the list draws as before', async ($, on) => {
  mock.session(on)
  await prompt($, 'u1', 'listed prompt')
  const ui = await mountAt($, 'dock')
  expect(await ui.find({ type: 'Text', text: /listed prompt/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /Widen to 110\+ columns/ })).toBeUndefined()
})
