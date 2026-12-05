import { build } from 'esbuild';
import { fileURLToPath } from 'node:url';
await build({
  absWorkingDir: fileURLToPath(new URL('../', import.meta.url)),
  entryPoints: ['src/features/autoScores/runtime.js'],
  outfile: 'public/autoscores/runtime.js',
  bundle: true, format: 'iife', target: 'es2022',
});
