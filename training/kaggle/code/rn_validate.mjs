// Validate + normalise React Native components with esbuild (same engine as Jinie's backend checks).
// usage: node rn_validate.mjs in.jsonl out.jsonl
//   in:  {"id", "code", "ext"?}   out: {"id", "ok", "error"?, "code"?}
// TS/TSX is stripped to JavaScript, JSX is preserved, so every target has one consistent style.
import fs from 'node:fs';
import readline from 'node:readline';
import {createRequire} from 'node:module';

const require = createRequire(process.cwd() + '/');
const {transformSync} = require('esbuild');
const ALLOWED = new Set(['react', 'react-native', '@expo/vector-icons']);

export function check(code, ext = 'jsx') {
  const loader = ext === 'tsx' ? 'tsx' : 'jsx';
  // No `format` (it would rewrite `export default function`); verbatimModuleSyntax keeps `import React`
  // while still dropping `import type`.
  let normalized = transformSync(code, {loader, jsx: 'preserve', target: 'es2020', legalComments: 'none',
    tsconfigRaw: {compilerOptions: {verbatimModuleSyntax: true}}}).code;
  // Jinie's preview uses the classic JSX transform, so React must be in scope.
  if (!/^import\s+React\b/m.test(normalized)) {
    const named = /^import\s*\{([^}]*)\}\s*from\s*["']react["'];?/m;
    normalized = named.test(normalized)
      ? normalized.replace(named, (_, names) => `import React, {${names}} from "react";`)
      : 'import React from "react";\n' + normalized;
  }
  transformSync(normalized, {loader: 'jsx', target: 'es2020'}); // must compile as plain JSX
  if (!/export\s+default\b/.test(normalized) && !/export\s*\{[^}]*\bas\s+default\b/.test(normalized)) throw new Error('no default export');
  const sources = [...normalized.matchAll(/(?:\bfrom\s*|\bimport\s*|\brequire\(\s*)["']([^"']+)["']/g)].map((m) => m[1]);
  for (const s of sources) if (!ALLOWED.has(s) && !s.startsWith('@expo/vector-icons/')) throw new Error('import not allowed: ' + s);
  if (!sources.includes('react-native')) throw new Error('no react-native import');
  return normalized;
}

const [input, output] = process.argv.slice(2);
if (input && output) {
  const out = fs.createWriteStream(output);
  let total = 0, ok = 0;
  const rl = readline.createInterface({input: fs.createReadStream(input), crlfDelay: Infinity});
  for await (const line of rl) {
    if (!line.trim()) continue;
    const row = JSON.parse(line);
    total++;
    try {
      const code = check(row.code, row.ext);
      ok++;
      out.write(JSON.stringify({id: row.id, ok: true, code}) + '\n');
    } catch (e) {
      out.write(JSON.stringify({id: row.id, ok: false, error: String(e.message || e).split('\n')[0].slice(0, 200)}) + '\n');
    }
  }
  out.end();
  console.log(JSON.stringify({total, valid: ok, valid_rate: total ? +(ok / total).toFixed(4) : 0}));
}
