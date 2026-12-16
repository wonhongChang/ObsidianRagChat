// Run "npm run build" in frontend, then run with Playwright available to Node.
// Optional: set CHROMIUM_EXECUTABLE_PATH to an existing local Chrome binary.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const dist = path.resolve(__dirname, '../frontend/dist');
const out = path.resolve(__dirname, '../assets/screenshots');
const origin = 'http://readme-fixture.invalid';
const sampleLanguage = {
  ko: /[가-힣]/, en: /^[\x20-\x7e]+$/, ja: /[ぁ-んァ-ン一-龯]/,
};
const copy = {
  ko: { limit: '참조 노트 5개', newChat: '새 대화', cached: '캐시됨', count: '노트 8개' },
  en: { limit: '5 sources', newChat: 'New chat', cached: 'Cached', count: '8 notes' },
  ja: { limit: '参照 5件', newChat: '新しいチャット', cached: 'キャッシュ', count: 'ノート 8件' },
};

async function main() {
  assert(fs.existsSync(path.join(dist, 'index.html')), 'Build the frontend first.');
  const browser = await chromium.launch({
    headless: true, executablePath: process.env.CHROMIUM_EXECUTABLE_PATH || undefined,
    args: ['--disable-background-networking'],
  });
  try {
    for (const [lang, words] of Object.entries(copy)) {
      const context = await browser.newContext({
        viewport: { width: 980, height: 870 }, deviceScaleFactor: 1,
        colorScheme: 'light', reducedMotion: 'reduce', locale: lang, serviceWorkers: 'block',
      });
      const failures = [];
      // Fulfil from the built frontend only; never forward to a server, vault, or model.
      await context.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin === origin && route.request().method() === 'GET') {
          if (url.pathname === '/api/notes/count')
            return route.fulfill({ json: { success: true, count: 8 } });
          const name = url.pathname === '/' ? 'index.html' : url.pathname.slice(1);
          if (name === 'index.html' || name === 'favicon.svg' || /^assets\/[\w.-]+\.(?:js|css|svg)$/.test(name))
            return route.fulfill({ path: path.join(dist, name) });
        }
        failures.push('Unexpected network request');
        return route.abort('blockedbyclient');
      });
      const page = await context.newPage();
      page.on('pageerror', error => failures.push(error.message));
      for (const mode of ['', 'answer', 'tag', 'followup', 'cache']) {
        await page.setViewportSize({ width: 980, height: mode === 'tag' || mode === 'followup' ? 980 : 790 });
        await page.goto(origin + '/?lang=' + lang + (mode ? '&demo=' + mode : ''));
        await page.locator('.app-header .note-count').filter({ hasText: words.count }).waitFor();
        assert.equal(await page.locator('select.language-select').inputValue(), lang);
        assert.equal((await page.locator('button.note-limit').innerText()).trim(), words.limit);
        assert(await page.locator('button.composer-settings').isVisible());
        assert(await page.locator('textarea').isEditable());
        const turns = mode === 'followup' ? 2 : mode ? 1 : 0;
        if (mode) await page.locator('.chat-answer').last().waitFor();
        assert.equal(await page.locator('.examples button').count(), mode ? 0 : 3);
        assert.equal(await page.locator('.chat-question').count(), turns);
        assert.equal(await page.locator('.chat-answer').count(), turns);
        assert.equal(await page.locator('.chat-answer button.usage-button').count(), turns);
        if (mode) assert(await page.getByRole('button', { name: words.newChat, exact: true }).isEnabled());
        const passages = await page.locator('.source-row .source-section, .source-row p').allTextContents();
        assert.equal(passages.length, mode === 'followup' ? 6 : mode ? 4 : 0);
        for (const passage of passages) assert.match(passage, sampleLanguage[lang], lang + '/' + mode);
        if (mode === 'tag') {
          const citation = page.locator('button.citation').first();
          await citation.click();
          const source = page.locator('.chat-answer details.source-row[open]');
          await source.waitFor();
          assert.equal(await citation.getAttribute('aria-controls'), await source.getAttribute('id'));
          assert.match(await source.locator('summary').innerText(), /00_Demo_Index\.md/);
          await page.mouse.move(0, 0);
        }
        if (mode === 'cache') await page.getByText(words.cached, { exact: true }).waitFor();
        await page.evaluate(() => document.fonts.ready);
        // Fit the entire conversation, including any expanded evidence, without cropping the composer.
        if (mode) {
          const extra = await page.locator('.conversation').evaluate(el => el.scrollHeight - el.clientHeight);
          if (extra > 0) await page.setViewportSize({ width: 980, height: page.viewportSize().height + extra + 8 });
        }
        const layout = await page.evaluate(() => {
          const controls = Array.from(document.querySelectorAll('button, input, select, textarea, summary'));
          return {
            horizontalOverflow: document.documentElement.scrollWidth > innerWidth,
            clippedControls: controls.some(el => {
              const r = el.getBoundingClientRect();
              return r.width && (r.left < 0 || r.right > innerWidth + 1 || r.top < 0 || r.bottom > innerHeight + 1);
            }),
            clippedConversation: Array.from(document.querySelectorAll('.conversation'))
              .some(el => el.scrollHeight > el.clientHeight + 1),
          };
        });
        assert.deepEqual(layout, { horizontalOverflow: false, clippedControls: false, clippedConversation: false }, lang + '/' + mode);
        assert.deepEqual(failures, []);
        const filename = 'demo-' + lang + (mode ? '-' + mode : '') + '.png';
        await page.screenshot({ path: path.join(out, filename), animations: 'disabled' });
        console.log(filename);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
