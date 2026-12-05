// Converts Postman v2.1 collection JSON + environment JSON into Postman workspace (filesystem) YAML files.
const fs = require('fs');
const path = require('path');

const root = __dirname;
const col = JSON.parse(fs.readFileSync(path.join(root, 'Hackathon (DFSP transaction).postman_collection.json'), 'utf8'));
const env = JSON.parse(fs.readFileSync(path.join(root, 'hackathon.postman_environment.json'), 'utf8'));

const q = (s) => "'" + String(s).replace(/'/g, "''") + "'";
const block = (text, indent) => {
  const pad = ' '.repeat(indent);
  return '|-\n' + String(text).split(/\r?\n/).map((l) => (l.length ? pad + l : '')).join('\n');
};
const safe = (n) => n.replace(/[\/\\:*?"<>|]/g, '-');

const colDir = path.join(root, 'postman', 'collections', safe(col.info.name));
fs.mkdirSync(path.join(colDir, '.resources'), { recursive: true });

const scriptsYaml = (events, indent) => {
  const pad = ' '.repeat(indent);
  const out = [];
  for (const ev of events || []) {
    const code = (ev.script && ev.script.exec ? ev.script.exec : []).join('\n');
    if (!code.trim()) continue;
    const type = ev.listen === 'prerequest' ? 'beforeRequest' : 'afterResponse';
    out.push(`${pad}- type: ${type}`);
    out.push(`${pad}  language: text/javascript`);
    out.push(`${pad}  code: ${block(code, indent + 4)}`);
  }
  return out;
};

// collection definition
const defLines = ['$kind: collection', `name: ${q(col.info.name)}`];
if (col.variable && col.variable.length) {
  defLines.push('variables:');
  for (const v of col.variable) {
    defLines.push(`  - key: ${q(v.key)}`);
    defLines.push(`    value: ${q(v.value == null ? '' : v.value)}`);
  }
}
const colScripts = scriptsYaml(col.event, 2);
if (colScripts.length) {
  defLines.push('scripts:');
  defLines.push(...colScripts);
}
fs.writeFileSync(path.join(colDir, '.resources', 'definition.yaml'), defLines.join('\n') + '\n');

const writeItems = (items, dir) => {
  let order = 1000;
  for (const it of items) {
    if (it.item) {
      const sub = path.join(dir, safe(it.name));
      fs.mkdirSync(path.join(sub, '.resources'), { recursive: true });
      const lines = ['$kind: collection', `name: ${q(it.name)}`, `order: ${order}`];
      const sc = scriptsYaml(it.event, 2);
      if (sc.length) {
        lines.push('scripts:');
        lines.push(...sc);
      }
      fs.writeFileSync(path.join(sub, '.resources', 'definition.yaml'), lines.join('\n') + '\n');
      writeItems(it.item, sub);
    } else {
      const r = it.request;
      const url = typeof r.url === 'string' ? r.url : r.url.raw;
      const lines = ['$kind: http-request'];
      if (safe(it.name) !== it.name) lines.push(`name: ${q(it.name)}`);
      lines.push(`method: ${r.method}`);
      lines.push(`url: ${q(url)}`);
      lines.push(`order: ${order}`);
      const hdrs = (r.header || []);
      if (hdrs.length) {
        lines.push('headers:');
        for (const h of hdrs) {
          lines.push(`  - key: ${q(h.key)}`);
          lines.push(`    value: ${q(h.value)}`);
          if (h.disabled) lines.push('    disabled: true');
        }
      }
      if (r.body && r.body.mode === 'raw' && r.body.raw != null) {
        const lang = r.body.options && r.body.options.raw && r.body.options.raw.language;
        lines.push('body:');
        lines.push(`  type: ${lang === 'json' ? 'json' : 'text'}`);
        lines.push(`  content: ${block(r.body.raw, 4)}`);
      }
      if (r.auth && r.auth.type && r.auth.type !== 'noauth') {
        const creds = r.auth[r.auth.type] || [];
        lines.push('auth:');
        lines.push(`  type: ${r.auth.type}`);
        lines.push('  credentials:');
        for (const c of creds) {
          lines.push(`    - key: ${q(c.key)}`);
          lines.push(`      value: ${q(c.value)}`);
        }
      }
      const sc = scriptsYaml(it.event, 2);
      if (sc.length) {
        lines.push('scripts:');
        lines.push(...sc);
      }
      fs.writeFileSync(path.join(dir, safe(it.name) + '.request.yaml'), lines.join('\n') + '\n');
    }
    order += 1000;
  }
};
writeItems(col.item, colDir);

// environment
fs.mkdirSync(path.join(root, 'postman', 'environments'), { recursive: true });
const envLines = [`name: ${q(env.name)}`, 'values:'];
for (const v of env.values) {
  envLines.push(`  - key: ${q(v.key)}`);
  envLines.push(`    value: ${q(v.value == null ? '' : v.value)}`);
  envLines.push(`    enabled: ${v.enabled !== false}`);
  envLines.push(`    type: ${v.type === 'secret' ? 'secret' : 'default'}`);
}
fs.writeFileSync(path.join(root, 'postman', 'environments', safe(env.name) + '.environment.yaml'), envLines.join('\n') + '\n');
console.log('Converted:', colDir);
