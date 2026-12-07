#!/usr/bin/env node
/* Phase 9 - browser validation of index.html (runbook §14 plus the phase 8b demo flow).

     node tests/validate_ui.js                 both modes, 1440px and 375px
     node tests/validate_ui.js --mode replay   replay only (the page opened as a file / published artifact)
     node tests/validate_ui.js --mode live     live only (starts python -m smig.serve --reset on a free port)

   Runbook §14: 25-row default; all 8 combinations in the filter; search for London / AFFLUENT / INCREASING;
   pagination including the final partial page in 100-row mode; no horizontal overflow; no identifiers visible;
   no console errors. Demo flow: Setup first with every later tab locked; run; steward gate blocks the load;
   decide; load and reconcile with 0 unexplained; presenter-only scenario coverage; reset; deep links.
   The identifier scan reads every rendered state (all profile tables, every mapping detail, every explorer page,
   every <details> opened) against every identifying value in the databases plus the export's PII patterns.
   Live mode leaves out/ as a real run; the script restores the recorded run with run-all --accept-all at the end.
   Exit code 0 when every check passes, 1 otherwise. Run from the repository root. */
const { chromium } = require('playwright');
const { spawn, spawnSync } = require('child_process');
const path = require('path'), net = require('net');

const ROOT = path.resolve(__dirname, '..');
const args = process.argv.slice(2), opt = k => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : null; };
const MODES = (opt('--mode') || 'both') === 'both' ? ['replay', 'live'] : [opt('--mode')];
const WIDTHS = (opt('--widths') || '1440,375').split(',').map(Number);
const VENV_PY = path.join(ROOT, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
const PY = process.env.PYTHON || (require('fs').existsSync(VENV_PY) ? VENV_PY : 'python3');   // the project's environment (uv sync) has PyYAML
const SEARCHES = ['London', 'AFFLUENT', 'INCREASING'];
const PII = [['party or customer id', /\b7[12]\d{8}\b/], ['ETS id', /\bETS\d{7}\b/], ['account or relationship id', /\b[AR]1\d{5}\b/],
  ['NIN', /\b[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b/], ['full postcode', /\b[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}\b/], ['birth date', /\b(19[1-9]\d|200\d)-\d{2}-\d{2}\b/]];

let failures = 0, passes = 0;
function check(label, ok, detail = '') {
  if (ok) passes++; else failures++;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${label}${!ok && detail ? '  -> ' + detail : ''}`);
}

function identifiers() {             // read once into memory; never written to disk or printed
  // the reference sentinel dates (1900-01-01 ...) are published constants named in rule text, not anyone's value
  const r = spawnSync(PY, ['-c', 'import json; from smig import gen, workflow as wf, reference as ref; c = gen.connect(); print(json.dumps(sorted(wf._identifiers(c) - ref.SENTINEL_DATES)))'], {cwd: ROOT, encoding: 'utf8', maxBuffer: 64 << 20});
  if (r.status) throw new Error('could not read identifiers: ' + r.stderr);
  return JSON.parse(r.stdout);
}
const escRe = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
function makeScanner(ids) {
  // whole-token, case-sensitive matches: a stored value appearing as its own token in the page
  const tokens = new Set(ids), multi = ids.filter(v => /\s/.test(v));
  return raw => {
    const hits = [];
    const text = raw.replace(/(^|[^A-Za-z0-9])[A9]*9[A9]*(?=$|[^A-Za-z0-9])/g, '$1#');   // value shapes (A = letter, 9 = digit) are not values
    for (const t of text.split(/[^A-Za-z0-9'\-]+/)) if (tokens.has(t)) hits.push('identifier value');
    for (const v of multi) if (new RegExp(`(^|[^A-Za-z0-9])${escRe(v)}($|[^A-Za-z0-9])`).test(text)) hits.push('identifier value');
    for (const [name, rx] of PII) if (rx.test(text)) hits.push(name);
    return hits;
  };
}

const freePort = () => new Promise(res => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
async function startServer() {
  const port = await freePort();
  const proc = spawn(PY, ['-m', 'smig.serve', '--reset', '--port', String(port)], {cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe']});
  let err = ''; proc.stderr.on('data', d => { err += d; });
  const base = `http://127.0.0.1:${port}/`;
  for (let i = 0; i < 120; i++) {
    try { const r = await fetch(base + 'api/state'); if (r.ok) return {proc, base}; } catch {}
    await new Promise(r => setTimeout(r, 500));
  }
  proc.kill(); throw new Error('live server did not start: ' + err);
}

async function run(mode, width, base, scan, canaries) {
  const tag = `[${mode} ${width}px]`;
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: 900}, acceptDownloads: true});
  const p = await ctx.newPage();
  const errors = [];
  p.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  p.on('pageerror', e => errors.push(e.message));
  p.on('dialog', d => d.accept());
  const T = 30000;
  const go = async hash => { await p.evaluate(h => { location.hash = h; }, hash); await p.waitForTimeout(60); };
  const overflow = async () => p.evaluate(() => document.documentElement.scrollWidth);
  const visibleText = () => p.evaluate(() => { document.querySelectorAll('section.tab.on details').forEach(d => { d.open = true; }); return document.querySelector('section.tab.on').innerText; });
  const leaks = [], overflows = [];
  const sweep = async label => {
    const sw = await overflow(); if (sw > width) overflows.push(`${label} (${sw}px)`);
    const h = scan(await visibleText()); if (h.length) leaks.push(`${label}: ${[...new Set(h)].join(', ')}`);
  };

  if (mode === 'live') await fetch(base + 'api/reset', {method: 'POST', body: '{}', headers: {'Content-Type': 'application/json'}});
  await p.goto(base); await p.waitForSelector('#tab-setup h1', {timeout: T});

  // ---------------------------------------------------------------- setup comes first, nothing run
  const modeText = await p.textContent('#mode-text');
  check(`${tag} mode badge says ${mode}`, mode === 'live' ? modeText.startsWith('Live') : modeText.startsWith('Replay'), modeText);
  const tabs = await p.$$eval('#tabs a', a => a.map(x => ({k: x.dataset.tab, locked: x.classList.contains('locked')})));
  check(`${tag} seven audience tabs, Setup first, readout last`, tabs.length === 7 && tabs[0].k === 'setup' && tabs[6].k === 'readout', JSON.stringify(tabs.map(t => t.k)));
  check(`${tag} every tab after Setup is locked before the run`, tabs.slice(1).every(t => t.locked));
  const eyebrows = await p.$$eval('#tab-setup .eyebrow', e => e.map(x => x.textContent.replace(/\d/g, '').trim()));
  check(`${tag} Setup has Connect, Metadata and Run`, JSON.stringify(eyebrows) === JSON.stringify(['CONNECT', 'METADATA', 'RUN']), JSON.stringify(eyebrows));
  check(`${tag} source, target and baseline cards`, (await p.$$('#tab-setup .card.db')).length === 3);
  const notConnected = async () => {
    const tags = await p.$$eval('#tab-setup .card.db .top .tag', t => t.map(x => x.textContent));
    return tags.length === 3 && tags.every(t => t === 'Not connected') && !(await p.$('#tab-setup .tlist')) && (await p.$$('#tab-setup .meta > div')).length === 0;
  };
  check(`${tag} nothing is connected or read before the first step`, await notConnected());
  check(`${tag} copyable agent prompt for connecting`, /Connect to the savings migration source/.test(await p.textContent('#prompt')) && !!(await p.$('#copy-prompt')));
  check(`${tag} Run profiling and Load & reconcile disabled before connecting`, await p.isDisabled('#run-profile') && await p.isDisabled('#run-load'));
  await sweep('setup before connecting');
  await p.click('#tabs a[data-tab=readout]');
  check(`${tag} a locked tab explains what to run`, /fills in after/.test(await p.textContent('#tab-readout h2')));

  // ---------------------------------------------------------------- connect and read the metadata
  await p.click('#go-run'); await p.click('#run-connect');
  await p.waitForSelector('#tab-setup .meta > div', {timeout: 60000}); await p.waitForFunction(() => window.__bdp.idle(), null, {timeout: 60000});
  const conTags = await p.$$eval('#tab-setup .card.db .top .tag', t => t.map(x => x.textContent));
  check(`${tag} the three databases show as connected`, conTags.length === 3 && conTags.every(t => t !== 'Not connected'), conTags.join('; '));
  const tgtRows = await p.$$eval('#tab-setup .db.tgt summary span:last-child', s => s.map(x => x.textContent));
  check(`${tag} target tables are empty before the load`, tgtRows.length === 3 && tgtRows.every(t => t.startsWith('0 rows')), tgtRows.join('; '));
  check(`${tag} ten metadata items`, (await p.$$('#tab-setup .meta > div')).length === 10);
  const conSteps = await p.$$eval('.steps li', l => l.map(x => x.className.split(' ')[0]));
  check(`${tag} connect and metadata done, the rest to run`, JSON.stringify(conSteps) === JSON.stringify(['done', 'done', 'todo', 'todo', 'todo', 'todo', 'todo']), conSteps.join(','));
  check(`${tag} the connect button goes once done`, !(await p.$('#run-connect')));
  check(`${tag} copyable agent prompt for profiling`, /Profile the savings migration source/.test(await p.textContent('#prompt')));
  check(`${tag} Load & reconcile disabled before the run`, await p.isDisabled('#run-load'));
  await sweep('setup');

  // ---------------------------------------------------------------- run profiling, stop at the gate
  await p.click('#run-profile');
  await p.waitForSelector('#run-accept', {timeout: 120000});
  const steps = await p.$$eval('.steps li', l => l.map(x => x.className.split(' ')[0]));
  check(`${tag} profile and propose done, review waiting`, JSON.stringify(steps) === JSON.stringify(['done', 'done', 'done', 'done', 'wait', 'todo', 'todo']), steps.join(','));
  check(`${tag} the gate keeps Load & reconcile disabled`, await p.isDisabled('#run-load'));
  check(`${tag} prompt moves on to the steward review`, /Walk me through the mapping proposals/.test(await p.textContent('#prompt')));
  await sweep('setup after profiling');

  // ---------------------------------------------------------------- steward review
  await p.click('#run-review'); await p.waitForSelector('#mp-table');
  check(`${tag} gate shows pending proposals`, /Steward gate:.*pending/.test(await p.textContent('#tab-mapping .verdict')));
  await go('mapping/BA001.SEX');
  await p.fill('#dec-comment', 'checked against the agreed crosswalk'); await p.click('[data-dec=accept]');
  await p.waitForFunction(() => document.querySelector('#mp-table tr.open td:nth-child(5)')?.textContent === 'accept', null, {timeout: T});
  check(`${tag} a steward decision is recorded`, true);
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('#dl-decisions')]);
  const dec = JSON.parse(require('fs').readFileSync(await dl.path(), 'utf8')).decisions['BA001.SEX'] || {};
  check(`${tag} decisions.json carries the decision, fingerprint and comment`, dec.decision === 'accept' && /\|Code \/ type mapping$/.test(dec.fingerprint || '') && (mode === 'live' || dec.comment === 'checked against the agreed crosswalk'), JSON.stringify(dec));
  await p.click('#mp-accept'); await p.waitForSelector('#tab-mapping .verdict.ok', {timeout: T});
  check(`${tag} gate clears once every proposal is decided`, /gate clear/.test(await p.textContent('#tab-mapping .verdict.ok')));
  const targets = await p.$$eval('#mp-table tr.click', r => r.map(x => x.dataset.t));
  for (const t of targets) { await go('mapping/' + encodeURIComponent(t)); await sweep('mapping ' + t); }

  // ---------------------------------------------------------------- load and reconcile
  await go('setup/run'); await p.click('#run-load');
  await p.waitForSelector('#run-readout', {timeout: 120000});
  check(`${tag} all seven steps done`, (await p.$$eval('.steps li.done', l => l.length)) === 7);
  check(`${tag} target tables loaded`, (await p.$$eval('#tab-setup .db.tgt summary span:last-child', s => s.map(x => x.textContent))).every(t => !t.startsWith('0 rows')));
  await p.click('#run-readout'); await p.waitForSelector('#tab-readout h1');
  const h1 = await p.textContent('#tab-readout h1');
  check(`${tag} readout: findings, every row accounted for, 0 unexplained`, /^\d+ findings in the source data; every source row accounted for, 0 unexplained$/.test(h1), h1);
  check(`${tag} no tab is locked after reconcile`, (await p.$$('#tabs a.locked')).length === 0);

  // ---------------------------------------------------------------- audience wording
  let words = '';
  for (const t of ['setup', 'profile', 'mapping', 'segmentation', 'hypotheses', 'reconcile', 'readout']) { await go(t); words += await visibleText(); await sweep(t); }
  check(`${tag} the audience never reads "planted"`, !/planted/i.test(words));
  check(`${tag} no scenario ids outside presenter mode`, (await p.$$('.sid')).length === 0 && !/\bS(0[1-9]|1[0-7]) [A-Z]/.test(words));   // CUSCAT codes such as S03 are data, not scenario ids
  await go('profile');
  for (const t of await p.$$eval('#pf-table option', o => o.map(x => x.value))) { await go('profile/' + t); await sweep('profile ' + t); }

  // ---------------------------------------------------------------- runbook §14: cross-dimension explorer
  await go('segmentation'); await p.waitForSelector('#cx-table');
  const rows = () => p.$$eval('#cx-table tbody tr', r => r.length), info = () => p.textContent('#cx-info');
  const total = +(await info()).match(/of (\d+)$/)[1];
  check(`${tag} §14 explorer shows 25 rows by default`, (await rows()) === 25 && (await p.inputValue('#cx-size')) === '25', await info());
  const combos = await p.$$eval('#cx-combo option', o => o.map(x => x.value).filter(Boolean));
  check(`${tag} §14 all 8 combinations in the filter`, combos.length === 8, String(combos.length));
  for (const c of combos) { await p.selectOption('#cx-combo', c); const n = await rows(); if (!n) check(`${tag} §14 combination ${c} has rows`, false); }
  await p.selectOption('#cx-combo', '');
  for (const q of SEARCHES) {
    await p.fill('#cx-search', q);
    const txt = await p.$$eval('#cx-table tbody tr', r => r.map(x => x.innerText));
    check(`${tag} §14 search "${q}" returns only matching rows`, txt.length > 0 && txt.every(t => t.toLowerCase().includes(q.toLowerCase())), `${txt.length} rows`);
  }
  await p.fill('#cx-search', '');
  await p.selectOption('#cx-size', '100');
  const pages = Math.ceil(total / 100), last = total - 100 * (pages - 1);
  for (let i = 1; i < pages; i++) { await sweep(`explorer page ${i}`); await p.click('#cx-next'); }
  await sweep(`explorer page ${pages}`);
  check(`${tag} §14 final partial page in 100-row mode (${last} of ${total})`, (await rows()) === last && (await info()).startsWith(`Page ${pages} of ${pages}`) && await p.isDisabled('#cx-next'), await info());
  await p.click('#cx-prev');
  check(`${tag} §14 previous page restores 100 rows`, (await rows()) === 100);
  const suppressed = await p.$$eval('#cx-table td[data-l=Count]', c => c.map(x => x.textContent));
  check(`${tag} small cells are suppressed, never shown below 10`, suppressed.every(t => t === 'n<10' || +t.replace(/,/g, '') >= 10));

  // ---------------------------------------------------------------- presenter settings
  await p.click('#gear'); await p.check('#pp-pres'); await p.keyboard.press('Escape');
  check(`${tag} presenter mode adds Scenario coverage`, !!(await p.$('#tabs a[data-tab=scenarios]')));
  await p.click('#tabs a[data-tab=scenarios]'); await p.waitForSelector('#tab-scenarios table');
  const scen = await p.$$eval('#tab-scenarios .card tbody tr', r => r.length);
  check(`${tag} scenario coverage lists every scenario`, scen === 18, String(scen));
  const ver = await p.$$eval('#tab-scenarios .card tbody td[data-l=Verified]', c => c.map(x => x.textContent.startsWith('verified')));
  check(`${tag} every scenario verified: injected, detected, mapped, reconciled`, ver.length === 18 && ver.every(Boolean), `${ver.filter(Boolean).length}/18`);
  await sweep('scenarios');
  await go('readout');
  check(`${tag} presenter mode shows scenario ids on findings`, (await p.$$('#tab-readout .sid')).length > 0);
  await p.click('#gear'); await p.uncheck('#pp-pres'); await p.keyboard.press('Escape');
  check(`${tag} presenter mode off hides them again`, !(await p.$('#tabs a[data-tab=scenarios]')) && (await p.$$('#tab-readout .sid')).length === 0);

  // ---------------------------------------------------------------- reset
  await p.click('#gear'); await p.click('#pp-reset');
  await p.waitForFunction(() => document.querySelectorAll('#tabs a.locked').length === 6, null, {timeout: 120000}).catch(() => {});
  check(`${tag} reset returns to Setup with every later tab locked`, (await p.$$('#tabs a.locked')).length === 6 && (await p.evaluate(() => location.hash)) === '#setup');
  check(`${tag} reset disconnects: nothing connected or read`, await notConnected());

  // ---------------------------------------------------------------- deep link (replay: opens straight onto the evidence)
  if (mode === 'replay') {
    const p2 = await (await browser.newContext({viewport: {width, height: 900}})).newPage(); p2.on('pageerror', e => errors.push(e.message));
    await p2.goto(base + '#hypotheses/H2'); await p2.waitForSelector('#H2', {timeout: T});
    check(`${tag} a shared deep link opens on its evidence`, true);
  }

  // the scan must bite: a real party id and NIN put into the rendered page are caught (then removed)
  for (const [name, v] of canaries) {
    await p.evaluate(x => { const e = document.createElement('p'); e.id = 'canary'; e.textContent = `Note ${x}.`; document.querySelector('section.tab.on').appendChild(e); }, v);
    check(`${tag} the identifier scan catches a real ${name} in the page`, scan(await visibleText()).length > 0);
    await p.evaluate(() => document.getElementById('canary').remove());
  }
  check(`${tag} §14 no horizontal overflow`, overflows.length === 0, overflows.join('; '));
  check(`${tag} §14 no identifiers visible`, leaks.length === 0, leaks.slice(0, 5).join('; '));
  check(`${tag} §14 no console errors`, errors.length === 0, errors.slice(0, 3).join(' | '));
  await browser.close();
}

// ---------------------------------------------------------------- phase 10b: walk demo_script.md in order (replay)
// Every tab, button, checkbox and deep link the script names must exist at the point the script names it; the buttons
// that move the run on are pressed, so the walk follows the presenter from Setup to the readout and back to reset.
async function walkScript(browser, base, width) {
  const tag = `[script ${width}px]`, fs = require('fs');
  const text = fs.readFileSync(path.join(ROOT, 'demo_script.md'), 'utf8');
  const CUE = /\*\*([^*]+)\*\* tab|`([^`]+)` (button|checkbox)|`(#[a-z]+(?:\/[^`]*)?)`/g;
  const cues = [...text.matchAll(CUE)].map(m => m[1] ? ['tab', m[1]] : m[2] ? [m[3], m[2]] : ['link', m[4]]);
  const headline = (text.match(/\*\*Readout\*\* tab headline: "([^"]+)"/) || [])[1];
  check(`${tag} the script names tabs, buttons and deep links`, cues.length > 30 && !!headline, `${cues.length} cues`);
  const py = spawnSync(PY, ['-c', 'import json; from smig import demo_script as d; print(json.dumps(d.TABS))'], {cwd: ROOT, encoding: 'utf8'});
  const pyTabs = JSON.parse(py.stdout);
  const ctx = await browser.newContext({viewport: {width, height: 900}}); const p = await ctx.newPage();
  const errors = []; p.on('pageerror', e => errors.push(e.message)); p.on('dialog', d => d.accept());
  await p.goto(base); await p.waitForSelector('#tab-setup h1', {timeout: 30000});
  const pageTabs = await p.evaluate(() => Object.fromEntries(window.__bdp.tabs.map(([k, l, n]) => [k, [l, n]])));
  check(`${tag} the generator's tab labels and stages match the page`, JSON.stringify(pageTabs) === JSON.stringify(Object.fromEntries(Object.keys(pageTabs).map(k => [k, pyTabs[k]]))), JSON.stringify(pyTabs));
  const byLabel = Object.fromEntries(Object.entries(pageTabs).map(([k, [l]]) => [l, k]));
  const ADVANCE = new Set(['Connect & read metadata', 'Run profiling', 'Review mappings', 'Accept remaining (demo)', 'Load & reconcile', 'Open the readout', 'Reset the demo']);
  const idle = async () => { await p.waitForTimeout(100); await p.waitForFunction(() => window.__bdp.idle(), null, {timeout: 120000}); await p.waitForTimeout(100); };
  const onTab = () => p.evaluate(() => document.querySelector('section.tab.on')?.id);
  const bad = [];
  for (const [kind, v] of cues) {
    if (kind === 'tab') {
      const k = byLabel[v]; if (!k) { bad.push(`no tab "${v}"`); continue; }
      await p.evaluate(h => { location.hash = h; }, k); await p.waitForTimeout(80);
      if (await onTab() !== 'tab-' + k) bad.push(`tab "${v}" did not open`);
      else if (await p.$('section.tab.on .lockcard')) bad.push(`tab "${v}" is still locked where the script opens it`);
    } else if (kind === 'link') {
      const [k, ...rest] = v.slice(1).split('/'), item = rest.join('/');
      await p.evaluate(h => { location.hash = h; }, v.slice(1)); await p.waitForTimeout(80);
      if (await onTab() !== 'tab-' + k || await p.$('section.tab.on .lockcard')) { bad.push(`link ${v} did not open its evidence`); continue; }
      let ok = true;
      if (k === 'profile') ok = (await p.inputValue('#pf-table')) === item;
      else if (k === 'mapping' && !['refdata', 'unmapped'].includes(item)) ok = await p.evaluate(t => document.querySelector('#mp-table tr.open')?.dataset.t === t, item);
      else if (k === 'hypotheses') ok = !!(await p.$('#' + item));
      if (!ok) bad.push(`link ${v} opened the tab but not ${item}`);
    } else if (kind === 'checkbox') {
      const c = p.getByRole('checkbox', {name: new RegExp('^' + escRe(v))});
      if (!(await c.count())) { bad.push(`no checkbox "${v}"`); continue; }
      await c.first().check(); await p.waitForTimeout(80);
    } else {
      if (v === 'Presenter settings') { if (await p.isHidden('#panel')) await p.click('#gear'); await p.waitForTimeout(50); }
      const b = p.getByRole('button', {name: v, exact: true});
      if (!(await b.count())) { bad.push(`no button "${v}" where the script names it (on ${await onTab()})`); continue; }
      if (ADVANCE.has(v)) {
        if (await b.first().isDisabled()) { bad.push(`button "${v}" is disabled where the script presses it`); continue; }
        await b.first().click(); await idle();
        if (v === 'Open the readout') {
          const h1 = (await p.textContent('#tab-readout h1')).trim();
          check(`${tag} the readout headline matches the script`, h1 === headline, h1);
        }
      }
    }
  }
  check(`${tag} every tab, button, checkbox and deep link in the script exists where it is named`, bad.length === 0, bad.slice(0, 4).join('; '));
  const allButSetup = () => p.evaluate(() => { const a = [...document.querySelectorAll('#tabs a')]; return a.length > 1 && a.every(x => x.classList.contains('locked') === (x.dataset.tab !== 'setup')); });
  await p.waitForFunction(() => { const a = [...document.querySelectorAll('#tabs a')]; return a.every(x => x.classList.contains('locked') === (x.dataset.tab !== 'setup')); }, null, {timeout: 60000}).catch(() => {});
  check(`${tag} the script ends with the demo reset`, await allButSetup());
  check(`${tag} no console errors while walking the script`, errors.length === 0, errors.slice(0, 3).join(' | '));
  await ctx.close();
}

(async () => {
  process.chdir(ROOT);
  const ids = identifiers(), scan = makeScanner(ids);
  const canaries = [['party id', ids.find(v => /^7[12]\d{8}$/.test(v))], ['NIN', ids.find(v => /^[A-Z]{2}\d{6}[A-D]$/.test(v))]];
  if (canaries.some(([, v]) => !v)) throw new Error('no canary identifiers found');
  let server = null;
  try {
    for (const mode of MODES) {
      let base = 'file://' + path.join(ROOT, 'index.html');
      if (mode === 'live') { server = await startServer(); base = server.base; }
      for (const w of WIDTHS) {
        try { await run(mode, w, base, scan, canaries); }
        catch (e) { check(`[${mode} ${w}px] flow completed`, false, e.message.split('\n')[0]); }
      }
      if (mode === 'replay') {
        const b = await chromium.launch();
        try { await walkScript(b, base, WIDTHS[0]); } catch (e) { check('[script] walk completed', false, e.message.split('\n')[0]); }
        await b.close();
      }
      if (server) { server.proc.kill(); server = null; }
    }
  } finally {
    if (server) server.proc.kill();
    if (MODES.includes('live')) spawnSync(PY, ['-m', 'smig.workflow', 'run-all', '--accept-all'], {cwd: ROOT, stdio: 'ignore'});   // restore the recorded run
  }
  console.log(`\n${passes} passed, ${failures} failed`);
  process.exit(failures ? 1 : 0);
})();
