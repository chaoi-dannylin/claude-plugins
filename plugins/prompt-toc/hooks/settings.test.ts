import { expect, test } from 'claude-code/testing'

import { DEFAULTS, KEYS, LABELS, loadSettings, toggleSetting } from './settings'

test('absent store keys fall back to the defaults (every setting on)', () => {
  expect(loadSettings(() => undefined)).toEqual({ showTime: true, showTokens: true, showBreakdown: true, openByDefault: true, besideOnly: true })
  expect(DEFAULTS).toEqual({ showTime: true, showTokens: true, showBreakdown: true, openByDefault: true, besideOnly: true })
})

test('stored booleans override the defaults, one key per setting', () => {
  const store: Record<string, unknown> = { showTime: false, showTokens: false, showBreakdown: false, openByDefault: false, besideOnly: false }
  expect(loadSettings(k => store[k])).toEqual({ showTime: false, showTokens: false, showBreakdown: false, openByDefault: false, besideOnly: false })
  expect(loadSettings(k => (k === 'openByDefault' ? false : undefined))).toEqual({ showTime: true, showTokens: true, showBreakdown: true, openByDefault: false, besideOnly: true })
})

test('a non-boolean stored value is ignored', () => {
  expect(loadSettings(() => 'false')).toEqual(DEFAULTS)
})

test('every popover item is labelled with a capital first letter, in drawing order', () => {
  expect(KEYS).toEqual(['openByDefault', 'showTime', 'showTokens', 'showBreakdown', 'besideOnly'])
  for (const k of KEYS) expect(LABELS[k].charAt(0)).toBe(LABELS[k].charAt(0).toUpperCase())
})

test('toggleSetting flips one key and returns a new object', () => {
  const s = { showTime: true, showTokens: true, showBreakdown: true, openByDefault: false, besideOnly: true }
  const t = toggleSetting(s, 'showTime')
  expect(t).toEqual({ showTime: false, showTokens: true, showBreakdown: true, openByDefault: false, besideOnly: true })
  expect(s.showTime).toBe(true)
  expect(toggleSetting(t, 'showTime')).toEqual(s)
})
