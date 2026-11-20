import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { test } from 'node:test'

const require = createRequire(import.meta.url)
const postcss = createRequire(require.resolve('vite/package.json'))('postcss')

for (const [label, path] of [
  ['source', '../src/style.css'],
  ['built', '../../../static/vue/attendance/attendance.css'],
]) {
  test(`${label} CSS cannot change another JMS module or the global document`, () => {
    const ast = postcss.parse(readFileSync(new URL(path, import.meta.url), 'utf8'))
    let selectors = 0
    ast.walkRules(rule => {
      let parent = rule.parent
      while (parent) { if (parent.type === 'atrule' && /keyframes$/i.test(parent.name)) return; parent = parent.parent }
      for (const selector of rule.selectors) {
        assert.ok(selector.includes('#jms-attendance-root'), `Unscoped CSS selector: ${selector}`)
        selectors++
      }
    })
    assert.ok(selectors > 100)
    ast.walkAtRules(/keyframes$/i, rule => assert.match(rule.params, /^jms-attendance-/, 'Animation names must not collide with JMS animations.'))
  })
}

test('Jinja mounts the module in the existing JMS layout and uses the stable build names', () => {
  const template = readFileSync(new URL('../../../templates/attendance.html', import.meta.url), 'utf8')
  assert.match(template, /extends "base\.html"/)
  assert.match(template, /id="jms-attendance-root"/)
  assert.match(template, /vue\/attendance\/attendance\.css/)
  assert.match(template, /vue\/attendance\/attendance\.js/)
  assert.doesNotMatch(template, /<html|<body|<aside|csrf_token/)
})

test('all attendance date inputs opt out of the JMS date enhancer before mounting', () => {
  const daily = readFileSync(new URL('../src/views/DailyView.vue', import.meta.url), 'utf8')
  const reports = readFileSync(new URL('../src/views/ReportsView.vue', import.meta.url), 'utf8')
  const fields = [...`${daily}\n${reports}`.matchAll(/<input\b[^>]*\btype="date"[^>]*>/g)]
  assert.equal(fields.length, 3, 'Daily attendance and both report range fields should use native date inputs.')
  for (const [field] of fields) {
    assert.match(field, /data-erpdp="attendance-native"/, 'erp-lib.js must skip the field instead of injecting a permanently disabled date control.')
    assert.doesNotMatch(field, /erp-dp-native/, 'The real attendance date input must remain visible.')
  }
})
