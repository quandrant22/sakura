import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { mkdir, writeFile } from 'node:fs/promises';

const [edgePath, sourcePath, outputPath, frameCountText, frameDelayText] = process.argv.slice(2);
const frameCount = Number.parseInt(frameCountText, 10);
const frameDelayMs = Number.parseInt(frameDelayText, 10);
if (
  !edgePath ||
  !sourcePath ||
  !outputPath ||
  !Number.isInteger(frameCount) ||
  frameCount < 2 ||
  !Number.isInteger(frameDelayMs) ||
  frameDelayMs < 1
) {
  throw new Error(
    'Usage: capture_orb_frames.mjs <edge> <html> <output-dir> <frame-count> <frame-delay-ms>',
  );
}
const frameStepSeconds = frameDelayMs / 1000;
const loopSeconds = (frameCount * frameStepSeconds).toFixed(3);

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const require = createRequire(path.join(root, 'mobile', 'package.json'));
const { chromium } = require('playwright-core');
const browser = await chromium.launch({
  executablePath: edgePath,
  headless: true,
  args: ['--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
});

async function openCapturePage(state) {
  const page = await browser.newPage({
    viewport: { width: 450, height: 450 },
    deviceScaleFactor: 1,
  });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.abort());
  await page.goto(`${pathToFileURL(sourcePath).href}?embed=1&manual=1&capture=1&loopSec=${loopSeconds}`, {
    waitUntil: 'domcontentloaded',
    timeout: 30000,
  });
  await page.waitForFunction(
    () => typeof window.setSakuraState === 'function' && typeof window.advanceFrame === 'function',
    null,
    { timeout: 30000 },
  );
  await page.evaluate((nextState) => window.setSakuraState(nextState, 0), state);
  for (let frame = 0; frame < 120; frame += 1) {
    await page.evaluate((dt) => window.advanceFrame(dt), frameStepSeconds);
  }
  await page.evaluate(() => window.advanceFrame(0));
  return page;
}

try {
  await mkdir(outputPath, { recursive: true });
  const idlePage = await openCapturePage('idle');
  for (let frame = 0; frame < frameCount; frame += 1) {
    if (frame > 0) {
      await idlePage.evaluate((dt) => window.advanceFrame(dt), frameStepSeconds);
    }
    const png = await idlePage.locator('#canvas-main').screenshot({ type: 'png' });
    const filename = path.join(outputPath, `frame-${String(frame).padStart(3, '0')}.png`);
    await writeFile(filename, png);
  }
  await idlePage.close();

  const aodPage = await openCapturePage('aod');
  const aodPng = await aodPage.locator('#canvas-main').screenshot({ type: 'png' });
  await writeFile(path.join(outputPath, 'sakura_orb_aod.png'), aodPng);
  await aodPage.close();
} finally {
  await browser.close();
}
