// Behavioural acceptance tests for a generated app: opens the built app in a real headless browser
// (installed Edge/Chrome via playwright-core) and exercises each approved screen like a user would.
// Usage: node scripts/behaviour-tests.mjs <previewDir> <plan.json>
//   plan.json = {"pages": [...], "requirements": {"page": "REQ-001"}, "screens": {page: screen_config}}
// Prints a JSON array of results: {id, requirement, page, name, status: passed|failed|not_run, kind, detail}.
import {createRequire} from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const require = createRequire(new URL('../frontend/package.json', import.meta.url));
const [previewDir, planPath] = process.argv.slice(2);
const plan = JSON.parse(fs.readFileSync(planPath, 'utf8'));
const pages = plan.pages;
const req = (page) => plan.requirements[page] || null;
const results = [];
let counter = 0;
const record = (page, name, status, detail = '') =>
  results.push({id: `BEHAVIOUR-${String(++counter).padStart(3, '0')}`, requirement: req(page), page, name,
    status, kind: 'behaviour', detail: String(detail).slice(0, 400)});

async function launch() {
  let chromium;
  try { ({chromium} = require('playwright-core')); } catch { return null; }
  const executable = process.env.JINIE_BROWSER;
  const attempts = executable ? [{executablePath: executable}] : [{channel: 'msedge'}, {channel: 'chrome'}, {}];
  for (const option of attempts) {
    try { return await chromium.launch({headless: true, ...option}); } catch { /* try next */ }
  }
  return null;
}

const browser = await launch();
if (!browser) {
  for (const page of pages) record(page, `${page} screen behaviour (needs Edge or Chrome installed)`, 'not_run', 'No browser available');
  console.log(JSON.stringify(results));
  process.exit(0);
}
const base = pathToFileURL(path.join(previewDir, 'index.html')).href;

async function open(page) {
  const context = await browser.newContext({viewport: {width: 420, height: 900}});
  const tab = await context.newPage();
  const errors = [];
  tab.on('pageerror', (e) => errors.push(e.message));
  await tab.goto(`${base}?page=${encodeURIComponent(page)}`);
  await tab.locator(`[id="jinie-page-${page}"]`).waitFor({timeout: 10000});
  return {tab, context, errors};
}

async function test(page, name, body) {
  let session;
  try {
    session = await open(page);
    await body(session.tab);
    const hidden = await session.tab.locator('#preview-error').isHidden();
    if (session.errors.length || !hidden) throw new Error(session.errors[0] || 'Preview error shown');
    record(page, name, 'passed');
  } catch (error) {
    record(page, name, 'failed', error.message.split('\n')[0]);
  } finally {
    await session?.context.close();
  }
}

const has = (p) => pages.includes(p);
const text = (tab, value) => tab.getByText(value, {exact: false}).first().waitFor({timeout: 5000});
async function addFirstProduct(tab) {
  const add = tab.getByRole('button', {name: /^Add .+ to bag$/}).first();
  await add.waitFor({timeout: 5000});
  await add.click();
}
const bag = (tab, n) => tab.getByRole('button', {name: new RegExp(`Bag · ${n}$`)}).waitFor({timeout: 5000});

try {
  for (const page of pages) {
    const sc = plan.screens?.[page] || {};
    await test(page, `${page} screen opens and renders without runtime errors`, async () => {});
    if (page === 'products' || (page === 'home' && sc.composition)) {
      await test(page, 'Adding a product updates the bag', async (tab) => {
        await addFirstProduct(tab);
        if (has('cart')) await bag(tab, 1); else await text(tab, 'added to bag');
      });
    }
    if (page === 'products' && has('detail')) {
      await test('detail', 'Opening a product shows its detail screen', async (tab) => {
        await tab.goto(`${base}?page=products`);
        await tab.getByRole('button', {name: /^View /}).first().click();
        await tab.locator('[id="jinie-page-detail"]').waitFor({timeout: 5000});
      });
    }
    if (page === 'search') {
      await test(page, 'Search with no matches shows an empty state', async (tab) => {
        await tab.getByRole('textbox').first().fill('zzzz-no-match');
        await text(tab, 'No products match your search.');
      });
    }
    if (page === 'cart') {
      await test(page, 'Empty bag explains that it is empty', async (tab) => {
        await text(tab, 'empty');
      });
    }
    if (page === 'checkout') {
      await test(page, 'Checkout rejects missing name/address, then places an order', async (tab) => {
        if (has('products')) {
          await tab.goto(`${base}?page=products`);
          await addFirstProduct(tab);
          await tab.getByRole('button', {name: /Bag · 1$/}).click();
          await tab.getByRole('button', {name: /Proceed to Checkout/}).click();
          await tab.locator('[id="jinie-page-checkout"]').waitFor({timeout: 5000});
        }
        const place = tab.getByRole('button', {name: /Place Demo Order/});
        await place.click();
        await text(tab, 'Enter your name and a delivery address');
        if (has('products')) {
          await tab.getByLabel('Full name', {exact: true}).fill('Test Customer');
          await tab.getByLabel('Delivery address', {exact: true}).fill('House 12, Street 4, Islamabad');
          await place.click();
          await text(tab, 'Demo order saved on this device');
        }
      });
    }
    if (page === 'contact') {
      await test(page, 'Contact screen shows a way to reach the business', async (tab) => {
        const body = await tab.locator('[id="jinie-page-contact"]').innerText();
        if (!/@|\d{4}|call|email|whatsapp/i.test(body)) throw new Error('No contact details visible');
      });
    }
    if (page.startsWith('custom_') && sc.interaction === 'form') {
      await test(page, `${sc.title || page} form validates and saves a record`, async (tab) => {
        const save = tab.getByRole('button', {name: 'Save record'});
        const boxes = tab.getByRole('textbox');
        const count = await boxes.count();
        for (let i = 0; i < count; i++) await boxes.nth(i).fill('');
        await save.click();
        await text(tab, 'Complete each field before saving.');
        for (let i = 0; i < count; i++) await boxes.nth(i).fill('Sample value ' + (i + 1));
        await save.click();
        await text(tab, 'Record saved');
      });
    }
  }
} finally {
  await browser.close();
}
console.log(JSON.stringify(results));
