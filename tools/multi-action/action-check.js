// Action test driver: waits for __motionReady, dumps __motionResult (minus
// shots) to JSON, writes the three in-page screenshots to PNG files.
// Usage: node action-check.js <url> <outPrefix>
const puppeteer = require('puppeteer-core');
const fs = require('fs');
const crypto = require('crypto');

const POLICY = '/tmp/webgl-policy-all.txt';
if (!fs.existsSync(POLICY)) fs.writeFileSync(POLICY, 'hatch-webgl-all-origins-v1\n');
const policySha = crypto.createHash('sha256').update(fs.readFileSync(POLICY)).digest('hex');

(async () => {
  const [url, outPrefix] = process.argv.slice(2);
  const browser = await puppeteer.launch({
    executablePath: '/opt/meta-chromium/chrome',
    headless: 'new',
    args: [
      '--no-sandbox',
      '--disable-gpu-sandbox',
      '--allow-file-access-from-files',
      '--enable-unsafe-swiftshader',
      '--use-angle=swiftshader',
      `--hatch-webgl-allowed-domains-file=${POLICY}`,
      `--hatch-webgl-allowed-domains-sha256=${policySha}`,
      '--disable-dev-shm-usage',
      '--window-size=1280,800',
    ],
  });
  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 800 });
  page.on('pageerror', (e) => console.log('[pageerror]', String(e).slice(0, 500)));
  page.on('console', (m) => { if (m.type() === 'log') console.log('[page]', m.text().slice(0, 400)); });
  await page.goto(url, { waitUntil: 'load', timeout: 60000 });
  await page.waitForFunction('window.__motionReady === true', { timeout: 180000 });
  const res = await page.evaluate(() => {
    const r = window.__motionResult;
    return { summary: r.summary, samples: r.samples, dt: r.dt, shots: r.shots };
  });
  const { shots, ...rest } = res;
  fs.writeFileSync(`${outPrefix}_result.json`, JSON.stringify(rest, null, 2));
  console.log('RESULT', JSON.stringify(res.summary));
  console.log('samples:', res.samples.length, 'dt:', res.dt);
  for (const [name, dataUrl] of Object.entries(shots)) {
    const b64 = dataUrl.split(',')[1];
    fs.writeFileSync(`${outPrefix}_${name}.png`, Buffer.from(b64, 'base64'));
    console.log('saved', `${outPrefix}_${name}.png`);
  }
  await browser.close();
})().catch((e) => { console.error('ACTION_FAIL', e); process.exit(1); });
