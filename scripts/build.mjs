// Production build: hashed file names, code splitting, fonts as files. dist/ is rebuilt from scratch.
import esbuild from 'esbuild';
import fs from 'node:fs/promises';
import path from 'node:path';

const analyze = process.argv.includes('--analyze');
const target = ['chrome111', 'edge111', 'firefox115', 'safari16.4'];
await fs.rm('dist', { recursive: true, force: true });
await fs.mkdir('dist/assets/fonts', { recursive: true });

const result = await esbuild.build({
  entryPoints: { app: 'src/main.jsx', film: 'src/film/main.js' },
  bundle: true,
  splitting: true,
  format: 'esm',
  outdir: 'dist/assets',
  entryNames: '[name]-[hash]',
  chunkNames: 'chunk-[hash]',
  assetNames: '[name]-[hash]',
  minify: true,
  target,
  external: ['/assets/*'],
  jsx: 'automatic',
  define: { 'process.env.NODE_ENV': '"production"' },
  legalComments: 'none',
  metafile: true,
});

const fonts = [
  ['@fontsource-variable/schibsted-grotesk/files', ['schibsted-grotesk-latin-wght-normal.woff2', 'schibsted-grotesk-latin-ext-wght-normal.woff2']],
  ['@fontsource-variable/newsreader/files', ['newsreader-latin-wght-normal.woff2', 'newsreader-latin-ext-wght-normal.woff2', 'newsreader-latin-wght-italic.woff2']],
  ['@fontsource/ibm-plex-mono/files', ['ibm-plex-mono-latin-400-normal.woff2', 'ibm-plex-mono-latin-ext-400-normal.woff2', 'ibm-plex-mono-latin-500-normal.woff2', 'ibm-plex-mono-latin-ext-500-normal.woff2']],
];
for (const [dir, files] of fonts) {
  for (const file of files) await fs.copyFile(path.join('node_modules', dir, file), path.join('dist/assets/fonts', file));
}

// Written into the page itself: it asks for the first answers while everything else is still loading.
const first = await esbuild.build({ entryPoints: ['src/first.js'], bundle: true, write: false, format: 'iife', minify: true, target, legalComments: 'none' });

const outputs = Object.keys(result.metafile.outputs);
const app = outputs.find((f) => /app-.*\.js$/.test(f));
const js = path.basename(app);
const css = path.basename(outputs.find((f) => /app-.*\.css$/.test(f)));
const chunks = result.metafile.outputs[app].imports.filter((i) => i.kind === 'import-statement' && !i.external).map((i) => path.basename(i.path));
const html = `<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#dd4b39">
<title>GabiOS</title>
<script>${first.outputFiles[0].text.trim()}</script>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%23e8705a'/%3E%3Crect width='32' height='6' fill='%23281310'/%3E%3C/svg%3E">
<link rel="preload" href="/assets/fonts/schibsted-grotesk-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/assets/fonts/schibsted-grotesk-latin-ext-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
${[js, ...chunks].map((file) => `<link rel="modulepreload" href="/assets/${file}">`).join('\n')}
<link rel="stylesheet" href="/assets/${css}">
</head>
<body>
<div id="root"></div>
<noscript>GabiOS arayüzü için JavaScript gerekli.</noscript>
<script type="module" src="/assets/${js}"></script>
</body>
</html>
`;
await fs.writeFile('dist/index.html', html);
// The page backend/art_film.py opens in a hidden browser to turn drawings into films.
await fs.writeFile('dist/film.html', `<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>GabiOS film</title></head><body><script type="module" src="/assets/${path.basename(outputs.find((f) => /film-.*\.js$/.test(f)))}"></script></body></html>`);

let total = 0;
for (const [file, info] of Object.entries(result.metafile.outputs)) {
  total += info.bytes;
  console.log(`${(info.bytes / 1024).toFixed(1).padStart(8)} KB  ${file}`);
}
console.log(`${(total / 1024).toFixed(1).padStart(8)} KB  toplam (fontlar hariç)`);
if (analyze) await fs.writeFile('dist/meta.json', JSON.stringify(result.metafile));
