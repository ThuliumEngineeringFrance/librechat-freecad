import {build} from 'esbuild';
import {readFileSync} from 'node:fs';

const license = readFileSync('node_modules/three/LICENSE', 'utf8');
await build({
  entryPoints: ['cad.js'], bundle: true, minify: true, format: 'iife',
  // Escape multiline shader strings so Git line-ending conversions cannot alter them.
  supported: {'template-literal': false},
  globalName: 'FreeCADView', banner: {js: `/*! Three.js\n${license}*/`},
  outfile: '../plugin/librechat-freecad/server/cad.min.js',
});
