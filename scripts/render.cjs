// Print docs/src/*.html to docs/*.pdf and photograph index.html (docs/img/).
// Needs Node and Playwright:  npm i playwright && npx playwright install chromium
//   node scripts/render.cjs            everything
//   node scripts/render.cjs page       only the screenshots
//   node scripts/render.cjs docs       only the PDFs
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const { chromium } = require('playwright');

const root = path.join(__dirname, '..');
const want = process.argv[2] || 'all';
const url = (p) => pathToFileURL(path.join(root, p)).href;

(async () => {
  const browser = await chromium.launch();
  const problems = [];
  const open = async (options, file) => {
    const page = await browser.newPage(options);
    page.on('pageerror', (e) => problems.push(`${file}: ${e.message}`));
    page.on('console', (m) => { if (m.type() === 'error') problems.push(`${file}: ${m.text()}`); });
    await page.goto(url(file));
    await page.waitForTimeout(300);
    return page;
  };
  if (want !== 'page') {
    for (const f of fs.readdirSync(path.join(root, 'docs/src')).filter((q) => q.endsWith('.html'))) {
      const page = await open({}, `docs/src/${f}`);
      const over = await page.evaluate(() => [...document.querySelectorAll('.page')].map((p) => {
        const foot = p.querySelector('.foot').getBoundingClientRect().top;
        return Math.max(...[...p.children].filter((c) => !c.classList.contains('foot')).map((c) => c.getBoundingClientRect().bottom)) - foot;
      }));
      over.forEach((v, i) => { if (v > 0) problems.push(`${f}: page ${i + 1} is ${Math.round(v)} px too long`); });
      await page.pdf({ path: path.join(root, 'docs', f.replace('.html', '.pdf')), preferCSSPageSize: true, printBackground: true });
      console.log(f, 'pages', over.length, 'free px', over.map((v) => Math.round(-v)).join(', '));
      await page.close();
    }
  }
  if (want !== 'docs') {
    const shots = [['page_desktop.png', { viewport: { width: 1180, height: 1240 } }], ['page_mobile.png', { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true }]];
    for (const [name, options] of shots) {
      const page = await open({ colorScheme: 'light', ...options }, 'index.html');
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      if (wide > 0) problems.push(`${name}: page is ${wide} px wider than the screen`);
      await page.screenshot({ path: path.join(root, 'docs/img', name) });
      if (process.env.FULL_DIR) await page.screenshot({ path: path.join(process.env.FULL_DIR, 'full_' + name), fullPage: true });
      await page.close();
    }
  }
  await browser.close();
  if (problems.length) { console.error(problems.join('\n')); process.exit(1); }
  console.log('no errors');
})();
