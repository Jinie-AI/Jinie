// Turns a repository component that imports its own local files (styles, constants, small sub-components) into one
// self-contained component: esbuild inlines the local modules, keeps react / react-native / @expo/vector-icons
// external, preserves JSX, and react-native-vector-icons imports become the identical @expo/vector-icons sets.
// usage (cwd = frontend, for esbuild): node ../training/local/bundle_local.mjs in.jsonl out.jsonl
//   in:  {"id", "file", "repo", "licence", "path"}     out: candidate rows for build_dataset.py
import fs from 'node:fs';
import {createRequire} from 'node:module';

const require = createRequire(process.cwd() + '/');
const {build} = require('esbuild');
const EXTERNAL = ['react', 'react-native', '@expo/vector-icons', '@expo/vector-icons/*'];

const vectorIcons = {
  name: 'vector-icons',
  setup(b) {
    b.onResolve({filter: /^react-native-vector-icons\/\w+$/}, (args) => ({path: args.path, namespace: 'icons'}));
    b.onLoad({filter: /.*/, namespace: 'icons'}, (args) => {
      const set = args.path.split('/').pop();
      return {contents: `export {${set} as default} from "@expo/vector-icons";`, loader: 'js',
        resolveDir: process.cwd()};
    });
  },
};

const [input, output] = process.argv.slice(2);
const rows = fs.readFileSync(input, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l));
const out = fs.createWriteStream(output);
let ok = 0;
for (const row of rows) {
  try {
    const result = await build({
      entryPoints: [row.file], bundle: true, write: false, format: 'esm', jsx: 'preserve', target: 'es2020',
      platform: 'neutral', external: EXTERNAL, plugins: [vectorIcons], legalComments: 'none', logLevel: 'silent',
      loader: {'.js': 'jsx'}, mainFields: ['module', 'main'], charset: 'utf8',
    });
    let code = result.outputFiles[0].text
      .replace(/^\/\/ .*\n/gm, '')                                    // esbuild's file-path comments
      .replace(/export\s*\{\s*(\w+)\s+as\s+default\s*\};?\s*$/m, 'export default $1;')
      .trim();
    if (code.length > 9000 || code.split('\n').length > 300 || /__require|__commonJS|__toESM/.test(code)) continue;
    ok++;
    out.write(JSON.stringify({id: row.id, code, ext: 'jsx', source: 'github', repo: row.repo, licence: row.licence,
      path: row.path, name: null, group: row.repo}) + '\n');
  } catch {
    // missing assets, unresolved packages or syntax esbuild cannot bundle: skip
  }
}
out.end();
console.log(JSON.stringify({total: rows.length, bundled: ok}));
