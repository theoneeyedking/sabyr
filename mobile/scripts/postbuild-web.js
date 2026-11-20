#!/usr/bin/env node
// Доводка веб-сборки после `expo export --platform web` — для быстрой первой загрузки на мобильном интернете.
//   node scripts/postbuild-web.js dist
// 1. index.html: язык ru, предзагрузка шрифтов Onest параллельно с JS (иначе они ждут, пока выполнится бандл).
// 2. Рядом с текстовыми файлами — сжатые .br и .gz: Caddy отдаёт их без сжатия на лету (precompressed).
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const dist = path.resolve(process.argv[2] || 'dist');
const indexPath = path.join(dist, 'index.html');
if (!fs.existsSync(indexPath)) {
  console.error(`Нет ${indexPath} — сначала npx expo export --platform web`);
  process.exit(1);
}

function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else out.push(p);
  }
  return out;
}

const files = walk(dist);
const rel = (p) => '/' + path.relative(dist, p).split(path.sep).join('/');

// --- 1. index.html
const fonts = files.filter((f) => /assets\/fonts\/Onest_\d00\w+\.[0-9a-f]+\.ttf$/.test(f.split(path.sep).join('/')));
let html = fs.readFileSync(indexPath, 'utf8');
if (!html.includes('data-sabyr-preload')) {
  const bundle = (html.match(/<script src="([^"]+\.js)" defer><\/script>/) || [])[1];
  const preload = [
    ...(bundle ? [`<link rel="preload" href="${bundle}" as="script" data-sabyr-preload>`] : []),
    ...fonts.map((f) => `<link rel="preload" href="${rel(f)}" as="font" type="font/ttf" crossorigin data-sabyr-preload>`),
    '<meta name="theme-color" content="#F3F1EC">',
    '<meta name="description" content="Sabyr — пауза перед рискованным переводом: защита клиента банка от мошенников">',
  ].join('\n    ');
  html = html.replace('<html lang="en">', '<html lang="ru">')
    .replace('<meta httpEquiv="X-UA-Compatible" content="IE=edge" />', '')
    .replace('</head>', `    ${preload}\n  </head>`);
  fs.writeFileSync(indexPath, html);
}
console.log(`index.html: предзагрузка ${fonts.length} шрифтов`);

// --- 2. сжатые копии
const COMPRESS = /\.(js|css|html|json|svg|ttf|txt|map|mjs|ico|vtt)$/;
let before = 0;
let afterBr = 0;
for (const f of walk(dist)) {
  if (!COMPRESS.test(f) || f.endsWith('.br') || f.endsWith('.gz')) continue;
  const buf = fs.readFileSync(f);
  if (buf.length < 1024) continue;
  const br = zlib.brotliCompressSync(buf, {
    params: { [zlib.constants.BROTLI_PARAM_QUALITY]: 11, [zlib.constants.BROTLI_PARAM_SIZE_HINT]: buf.length },
  });
  fs.writeFileSync(`${f}.br`, br);
  fs.writeFileSync(`${f}.gz`, zlib.gzipSync(buf, { level: 9 }));
  before += buf.length;
  afterBr += br.length;
}
console.log(`сжато: ${(before / 1024).toFixed(0)} КБ → ${(afterBr / 1024).toFixed(0)} КБ (brotli)`);
