// Compiles the exported app's native entry (index.js -> App.jsx -> screens) the way Metro resolves it for
// Android/iOS: native files win over .web.js, every relative import must resolve, and JSX must parse.
// Packages (react, react-native, expo, ...) are left external because they ship in the user's node_modules.
import {createRequire} from 'node:module';
import path from 'node:path';
const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const {build} = require('esbuild');
const [source, platform = 'android'] = process.argv.slice(2);
if (!source) throw new Error('Usage: node scripts/check-native-bundle.mjs <source> [android|ios]');
const result = await build({
  entryPoints: [path.join(source, 'index.js')],
  bundle: true,
  write: false,
  metafile: true,
  format: 'esm',
  platform: 'neutral',
  jsx: 'automatic',
  loader: {'.js': 'jsx'},
  resolveExtensions: [`.${platform}.jsx`, `.${platform}.js`, '.native.jsx', '.native.js', '.jsx', '.js', '.json'],
  packages: 'external',
  logLevel: 'silent',
}).catch((error) => {
  console.error((error.errors || []).map((e) => `${e.location?.file || ''}:${e.location?.line || ''} ${e.text}`).join('\n') || String(error));
  process.exit(1);
});
const inputs = Object.keys(result.metafile.inputs).map((f) => path.relative(source, f).replaceAll('\\', '/'));
if (inputs.some((f) => f.endsWith('.web.js'))) {
  console.error('Native bundle resolved a web-only file: ' + inputs.filter((f) => f.endsWith('.web.js')).join(', '));
  process.exit(1);
}
console.log(JSON.stringify({platform, modules: inputs.length, files: inputs}));
