// One project preview tab. The bridge owns the private stdin/stdout channel.
const readline = require('node:readline');
const { chromium } = require(process.env.TABLET_PREVIEW_PLAYWRIGHT || 'playwright');

async function main() {
  const options = { headless: true, args: ['--disable-dev-shm-usage', '--disable-gpu'] };
  if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) options.executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
  const browser = await chromium.launch(options);
  try {
    const context = await browser.newContext({
      viewport: { width: 960, height: 640 }, acceptDownloads: false, serviceWorkers: 'block',
    });
    const origin = new URL(process.argv[2]).origin;
    const permitted = value => {
      const url = new URL(value);
      if (url.origin !== origin) return false;
      try {
        return !decodeURIComponent(url.pathname).split('/').some(segment =>
          /^(?:\.env(?:\.|$)|\.git$|id_(?:rsa|ed25519)(?:$|\.)).*|\.(?:pem|key)$/i.test(segment));
      } catch {
        return false;
      }
    };
    await context.route('**/*', route => {
      // A fresh context has no app tokens or cookies. Redirects must be checked too.
      if (!permitted(route.request().url())) return route.abort();
      return route.fetch({ maxRedirects: 0, timeout: 5000 }).then(response => {
        const location = response.headers().location;
        if (location && !permitted(new URL(location, response.url()))) return route.abort();
        return route.fulfill({ response });
      }).catch(() => route.abort());
    });
    if (!context.routeWebSocket) throw new Error('Playwright 1.48+ required');
    await context.routeWebSocket('**/*', route => {
      const url = new URL(route.url());
      if (url.protocol === 'ws:' && 'http://' + url.host === origin) route.connectToServer();
      else route.close();
    });
    const page = await context.newPage();
    context.on('page', popup => { if (popup !== page) popup.close().catch(() => {}); });
    await page.goto(process.argv[2], { waitUntil: 'domcontentloaded', timeout: 12000 });
    const lines = readline.createInterface({ input: process.stdin, terminal: false });
    const reply = value => process.stdout.write(JSON.stringify(value) + '\n');
    reply({ ready: true });
    for await (const line of lines) {
      try {
        const input = JSON.parse(line);
        switch (input.kind) {
          case 'frame': break;
          case 'tap': await page.mouse.click(input.x * 960, input.y * 640); break;
          case 'scroll': await page.mouse.move(input.x * 960, input.y * 640);
            await page.mouse.wheel(0, input.dy); break;
          case 'text': await page.keyboard.insertText(input.text); break;
          case 'key': await page.keyboard.press(input.key); break;
          default: throw new Error('Unknown input');
        }
        reply({ width: 960, height: 640, image: (await page.screenshot({ type: 'jpeg', quality: 68, timeout: 4000 })).toString('base64') });
      } catch {
        reply({ error: true });
      }
    }
  } finally {
    await browser.close();
  }
}
main().catch(() => { process.exitCode = 1; });
