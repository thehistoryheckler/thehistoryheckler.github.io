// Bundle the Meet-the-Heckler card with Three.js (tree-shaken, minified) using rolldown (pass the node_modules folder that holds three and rolldown).
//   node tools/bundle-card.mjs <path to a node_modules that has rolldown and three>
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const nm = path.resolve(process.argv[2]);
const require = createRequire(path.join(nm, 'noop.js'));
const { build } = require('rolldown');
const here = path.dirname(fileURLToPath(import.meta.url));

await build({
  input: path.join(here, 'heckler-card.src.js'),
  treeshake: { moduleSideEffects: false },
  resolve: { alias: { three: path.join(nm, 'three', 'build', 'three.module.js') } },
  output: { file: path.join(here, '..', 'static', 'heckler-card.js'), format: 'esm', minify: true,
            banner: '/* The History Heckler card scene. Includes three.js (MIT License, Copyright 2010-2025 three.js authors, https://threejs.org/). */' },
});
console.log('bundled');

