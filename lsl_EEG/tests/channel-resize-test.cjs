const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const assert = require('assert');

(async () => {
    const html = fs.readFileSync(path.join(__dirname, '../web/frontend.html'), 'utf8');
    const browser = await chromium.launch({ channel: 'msedge', headless: true });
    try {
        const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.route('http://eeg.test/**', route => route.fulfill(route.request().url().includes('/assets/') ? { contentType: 'text/javascript', body: '' } : { contentType: 'text/html', body: html }));
        await page.addInitScript(() => {
            window.WebSocket = class { static OPEN = 1; constructor() { window.__socket = this; } send() {} };
            window.fetch = async () => ({ ok: true, json: async () => ({ display_name: 'test', permissions: [] }) });
        });
        await page.goto('http://eeg.test/');
        await page.waitForSelector('.eeg-channel');
        assert.deepStrictEqual(
            await page.locator('#channel-select option:checked').evaluateAll(options => options.map(option => option.textContent)),
            ['C4', 'O1', 'Oz', 'O2'],
            'fatigue view defaults to the four requested channels'
        );
        assert.strictEqual(await page.locator('#vert-scale').inputValue(), '500', 'default range is 500 uV');
        for (const type of ['highpass', 'lowpass', 'notch']) {
            assert.strictEqual(await page.locator(`#filter-${type}`).getAttribute('aria-pressed'), 'true', `${type} filter defaults on`);
        }
        const channelBox = await page.locator('#eeg-channels').boundingBox();
        const initialHeights = await page.locator('.eeg-channel').evaluateAll(rows => rows.map(row => row.getBoundingClientRect().height));
        assert.strictEqual(initialHeights.length, 4);
        assert(Math.max(...initialHeights) - Math.min(...initialHeights) <= 1, 'four channels must have equal heights');
        assert(Math.abs(initialHeights.reduce((sum, height) => sum + height, 0) - channelBox.height) <= 2, 'channels fill the complete channel container');
        const canvas = await page.locator('#canvas-ch8').evaluate(el => ({ height: el.height, css: el.getBoundingClientRect().height }));
        assert(Math.abs(canvas.height - canvas.css * 2) <= 2, 'canvas resolution follows row height');
        await page.locator('#channel-select').selectOption(['8', '13']);
        await page.waitForTimeout(100);
        const twoHeights = await page.locator('.eeg-channel').evaluateAll(rows => rows.map(row => row.getBoundingClientRect().height));
        assert.strictEqual(twoHeights.length, 2);
        assert(Math.max(...twoHeights) - Math.min(...twoHeights) <= 1, 'selected channels are automatically rebalanced');
        assert(Math.abs(twoHeights[0] * 2 - channelBox.height) <= 2, 'two channels each occupy half of the container');
        for (const type of ['highpass', 'lowpass', 'notch']) {
            await page.locator(`#filter-${type}`).click();
        }
        await page.evaluate(() => window.__socket.onmessage({ data: JSON.stringify({ type: 'data', eeg: Array.from({ length: 16 }, () => [1, 2]), timestamps: [0, 0.008], stats: { total_samples: 2, dropped_packets: 0 } }) }));
        await page.waitForTimeout(300);
        assert.match(await page.locator('#status-ch8').textContent(), /0\.50 uVrms/, 'resized channel still processes and displays data');
        assert.deepStrictEqual(errors, []);
        console.log('PASS: visible channels evenly fill the channel container and canvas resolution follows layout');
    } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
