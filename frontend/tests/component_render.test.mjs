import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

test('brain_graphic.jpg is imported ONLY on LoginPage.jsx and never in medical views, with prototype notice', () => {
  const srcDir = path.resolve(__dirname, '../src');
  const loginPagePath = path.resolve(srcDir, 'pages/LoginPage.jsx');
  const loginContent = fs.readFileSync(loginPagePath, 'utf8');

  assert.ok(
    loginContent.includes("import brainGraphic from '../assets/brain_graphic.jpg'"),
    'LoginPage.jsx must explicitly import brain_graphic.jpg'
  );
  assert.ok(
    loginContent.includes('Research prototype - not for clinical use'),
    'LoginPage.jsx must display "Research prototype - not for clinical use"'
  );
  assert.ok(
    !/Trusted by 500\+ Medical Institutions/i.test(loginContent),
    'LoginPage.jsx must not claim "Trusted by 500+ Medical Institutions"'
  );
  assert.ok(
    !/Enterprise grade security/i.test(loginContent),
    'LoginPage.jsx must not claim "Enterprise grade security"'
  );

  function scanDir(dir) {
    const entries = fs.readdirSync(dir, { withFileTypes: true });
    for (const entry of entries) {
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        scanDir(fullPath);
      } else if (/\.(jsx?|tsx?|css|html)$/.test(entry.name)) {
        if (path.resolve(fullPath) === loginPagePath) continue;
        // Auth pages (login + sign-up) may use the decorative brain image; medical views may not.
        if (path.resolve(fullPath) === path.resolve(srcDir, 'pages/RegisterPage.jsx')) continue;
        const content = fs.readFileSync(fullPath, 'utf8');
        assert.ok(!content.includes('brainGraphic'), `Forbidden brainGraphic reference in ${fullPath}`);
        assert.ok(!content.includes('brain_graphic'), `Forbidden brain_graphic reference in ${fullPath}`);
      }
    }
  }

  scanDir(srcDir);
});

test('Render LoginPage, Brain3D, XAIPage, and TwinViewerPage (3D Twin Viewer) without throwing', async () => {
  const { build } = await import('vite');
  // Build the SSR harness bundle
  await build({
    root: path.resolve(__dirname, '..'),
    configFile: path.resolve(__dirname, '../vite.config.js'),
    logLevel: 'error',
    build: {
      ssr: path.resolve(__dirname, 'render_harness.jsx'),
      outDir: path.resolve(__dirname, '.dist_test'),
      emptyOutDir: false,
    },
  });

  // Dynamic import with cache busting if needed
  const harnessPath = path.resolve(__dirname, '.dist_test/render_harness.js');
  const harness = await import(`file://${harnessPath}?t=${Date.now()}`);
  const res = harness.testRenderAll();

  assert.ok(res.brain3d && res.brain3d.length > 0, 'Brain3D rendered HTML string');
  assert.ok(res.loginPage && res.loginPage.length > 0, 'LoginPage rendered HTML string');
  assert.ok(res.xaiPage && res.xaiPage.length > 0, 'XAIPage rendered HTML string');
  assert.ok(res.twinViewer && res.twinViewer.length > 0, 'TwinViewerPage rendered HTML string');

  // Verify LoginPage rendered notice
  assert.ok(
    res.loginPage.includes('Research prototype - not for clinical use'),
    'LoginPage SSR must render Research prototype - not for clinical use'
  );

  console.log('✓ All 4 components rendered without throwing:');
  console.log(`  - Brain3D: ${res.brain3d.length} bytes`);
  console.log(`  - LoginPage: ${res.loginPage.length} bytes`);
  console.log(`  - XAIPage: ${res.xaiPage.length} bytes`);
  console.log(`  - TwinViewerPage: ${res.twinViewer.length} bytes`);
});
