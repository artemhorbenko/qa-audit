// Summary for qa-audit suites: one line per check, candidate vs baseline when a
// baseline host runs too, known issues as warnings, and what was sent or blocked.
// Also writes qa-results.json (id, project, status, warnings) for the next audit.
const fs = require('fs');
const path = require('path');

class QaReporter {
  constructor() { this.rows = new Map(); this.projects = new Set(); }
  onTestEnd(test, result) {
    const id = test.title.split(' ')[0];
    const project = test.parent.project() ? test.parent.project().name : '';
    this.projects.add(project);
    const warn = test.annotations.concat(result.annotations || []).filter(a => a.type === 'warn').map(a => a.description);
    const sent = test.annotations.concat(result.annotations || []).filter(a => a.type === 'sent').map(a => a.description);
    let st = result.status === 'passed' ? (warn.length ? 'warn' : 'pass') : result.status === 'skipped' ? 'nc' : 'fail';
    const r = this.rows.get(id) || { id, title: test.title, by: {}, warn: [], sent: [] };
    const prev = r.by[project];
    if (prev && prev !== st) st = 'flaky';  // --repeat-each gave different results
    r.by[project] = st;
    r.warn.push(...warn); r.sent.push(...sent);
    this.rows.set(id, r);
  }
  onEnd() {
    const ps = [...this.projects];
    const lines = ['', 'qa-audit summary', ['check', ...ps].join(' | ')];
    for (const r of this.rows.values()) {
      const cells = ps.map(p => r.by[p] || '-');
      const diff = ps.length > 1 && new Set(cells.filter(c => c !== '-')).size > 1 ? '  <- differs' : '';
      lines.push(`${r.title.slice(0, 70)} | ${cells.join(' | ')}${diff}`);
      for (const w of [...new Set(r.warn)]) lines.push(`    warn: ${w}`);
      for (const s of [...new Set(r.sent)]) lines.push(`    sent (not blocked): ${s}`);
    }
    console.log(lines.join('\n'));
    try {
      fs.writeFileSync(path.join(__dirname, 'qa-results.json'), JSON.stringify([...this.rows.values()].map(r => ({ id: r.id, by: r.by, warn: [...new Set(r.warn)], sent: [...new Set(r.sent)] })), null, 1));
    } catch (e) { /* read-only folder */ }
  }
}
module.exports = QaReporter;
