
import { chromium } from '/home/grim/.local/share/mise/installs/npm-playwright/latest/node_modules/playwright/index.mjs';

const url = 'http://127.0.0.1:8791/';
const outDir = '/home/grim/Projects/reelforge/evidence/phase9/screenshots';
const errors = [];
const browser = await chromium.launch({ headless: true, executablePath: '/usr/bin/chromium' });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', (e) => errors.push(e.message));

await page.goto(url, { waitUntil: 'networkidle' });
await page.waitForSelector('text=Studio Dashboard');
await page.waitForSelector('text=Tutorial Demo Reel');
await page.screenshot({ path: `${outDir}/01_dashboard.png` });

await page.getByRole('button', { name: 'Import', exact: true }).click();
await page.waitForSelector('text=1. Source Video');
await page.waitForTimeout(400);
await page.screenshot({ path: `${outDir}/02_import.png` });

await page.getByRole('button', { name: 'Jobs', exact: true }).click();
await page.waitForSelector('text=Job History');
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/03_jobs.png` });

await page.getByRole('button', { name: 'Workspace', exact: true }).click();
await page.waitForSelector('text=Generated Reels');
await page.waitForTimeout(800);
await page.screenshot({ path: `${outDir}/04_workspace.png` });

await page.getByRole('button', { name: 'QA', exact: true }).click();
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/05_workspace_qa.png` });

await page.getByRole('button', { name: 'Hardware', exact: true }).click();
await page.waitForSelector('text=CPU & Memory');
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/06_hardware.png` });

await page.getByRole('button', { name: 'Export', exact: true }).click();
await page.waitForSelector('text=Export Center');
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/07_export.png` });

await page.getByRole('button', { name: 'Settings', exact: true }).click();
await page.waitForSelector('text=Cache Storage');
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/08_settings.png` });

// Test mobile-ish narrow layout
await page.setViewportSize({ width: 900, height: 760 });
await page.getByRole('button', { name: 'Dashboard', exact: true }).click();
await page.waitForTimeout(300);
await page.screenshot({ path: `${outDir}/09_dashboard_narrow.png` });

await browser.close();
console.log(JSON.stringify({ ok: errors.length === 0, errors }));
if (errors.length > 0) process.exit(1);
