import { test, expect, type Page } from '@playwright/test';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { gotoApp } from './helpers/app';
import { importVolume } from './helpers/import-volume';

/**
 * A bokuno (Fast) volume in this reader and in bokuno's own .html: the same lines, at the same
 * size and place, none rotated. Not part of the reader: mokuromanager's check.
 *
 * BOKUNO_VOLUME: the volume folder; <folder>.mokuro, <folder>.html and <folder>.cbz beside it.
 * BOKUNO_OUT: where the measurements and screenshots go.
 * HTML_KIND=mokuro: the volume is Best's (the mokuro fork, which writes bokuno's viewer too). Best keeps
 * tilted lines tilted: there a line must be tilted in both or in neither.
 */
const VOLUME = process.env.BOKUNO_VOLUME!;
const OUT = process.env.BOKUNO_OUT!;
const MOKURO_HTML = process.env.HTML_KIND === 'mokuro';
const same = (text: string) => text.replace(/\.\.\.|．．．/g, '…'); // the reader shows both as …

interface Glyph { x: number; y: number; w: number; h: number }
interface Line { text: string; fontSize: number; rotated: boolean; glyphs: Glyph[] }

// Every visible line of a page in image px relative to the page, with each character's box.
async function lines(page: Page, pageSel: string, lineSel: string): Promise<Line[]> {
  return page.evaluate(({ pageSel, lineSel }) => {
    const pageEl = document.querySelector<HTMLElement>(pageSel)!;
    const origin = pageEl.getBoundingClientRect();
    const scale = origin.width / pageEl.offsetWidth;
    const rel = (r: DOMRect) => ({
      x: (r.left - origin.left) / scale, y: (r.top - origin.top) / scale, w: r.width / scale, h: r.height / scale
    });
    const out = [];
    for (const line of pageEl.querySelectorAll<HTMLElement>(lineSel)) {
      const node = [...line.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.nodeValue) as Text | undefined;
      if (!node || getComputedStyle(line).display === 'none') continue;
      let transform = '';
      for (let el: HTMLElement | null = line; el && el !== pageEl; el = el.parentElement) {
        transform += getComputedStyle(el).transform === 'none' ? '' : getComputedStyle(el).transform;
      }
      out.push({
        text: node.data,
        fontSize: parseFloat(getComputedStyle(line).fontSize),
        rotated: /matrix\((?!1, 0, 0, 1)/.test(transform),
        glyphs: [...node.data].map((_, k) => {
          const range = document.createRange();
          range.setStart(node, k);
          range.setEnd(node, k + 1);
          return rel(range.getBoundingClientRect());
        })
      });
    }
    return out;
  }, { pageSel, lineSel });
}

test('a bokuno volume looks the same in the reader and in its html', async ({ page }) => {
  test.setTimeout(180_000);
  mkdirSync(OUT, { recursive: true });
  const name = basename(VOLUME);
  const mokuroPath = join(dirname(VOLUME), `${name}.mokuro`);
  const mokuro = JSON.parse(readFileSync(mokuroPath, 'utf8'));
  const pageCount = mokuro.pages.length;

  // The reader: imported as a user would, default settings.
  await gotoApp(page);
  await importVolume(page, {
    mokuro: mokuroPath,
    cbz: join(dirname(VOLUME), `${name}.cbz`),
    volumeUuid: mokuro.volume_uuid
  } as never);
  const reader: Line[][] = [];
  for (let i = 0; i < pageCount; i++) {
    await expect
      .poll(() => page.evaluate(({ t, v, i }) => {
        const target = `#/reader/${t}/${v}`;
        if (!location.hash.startsWith(target)) location.hash = target;
        const el = document.querySelector(`[data-page-index="${i}"]`);
        if (!el) { dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })); return false; }
        return el.getBoundingClientRect().width > 0 && el.querySelectorAll('.ocr-line').length > 0;
      }, { t: mokuro.title_uuid, v: mokuro.volume_uuid, i }), { timeout: 30_000, intervals: [300, 600, 1000] })
      .toBe(true);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(500);
    reader.push(await lines(page, `[data-page-index="${i}"]`, '.ocr-line'));
    await page.addStyleTag({ content: '.ocr-line { color: #c00 !important; background: rgba(255,255,255,.85) !important; opacity: 1 !important; visibility: visible !important; }' });
    await page.locator(`[data-page-index="${i}"]`).screenshot({ path: join(OUT, `reader-${i + 1}.png`) });
    await page.keyboard.press('ArrowLeft');
  }

  // The volume's html, with all text shown.
  const ours: Line[][] = [];
  await page.goto(pathToFileURL(join(dirname(VOLUME), `${name}.html`)).href);
  await page.evaluate(() => document.fonts.ready);
  // Both models' pages are bokuno's viewer (the mokuro fork writes it for Best too).
  await page.keyboard.press('t');
  for (let i = 0; i < pageCount; i++) {
    await page.waitForTimeout(300);
    ours.push(await lines(page, '.page', '.block p'));
    await page.addStyleTag({ content: '.block p { color: #c00 !important; }' });
    await page.locator('.page').first().screenshot({ path: join(OUT, `html-${i + 1}.png`) });
    await page.keyboard.press('ArrowLeft');
  }

  writeFileSync(join(OUT, 'measured.json'), JSON.stringify({ reader, ours }, null, 1));
  const centre = (g: Glyph) => [g.x + g.w / 2, g.y + g.h / 2];
  const report: string[] = [];
  let worst = 0;
  for (let i = 0; i < pageCount; i++) {
    expect(ours[i].map((l) => same(l.text)).sort(), `page ${i + 1}: the same lines`).toEqual(reader[i].map((l) => same(l.text)).sort());
    for (const r of reader[i]) {
      const o = ours[i].find((l) => same(l.text) === same(r.text))!;
      // Each character's centre, in the reader and here (the reader's … is one character for three).
      const off = Math.max(...r.glyphs.slice(0, o.glyphs.length).map((g, k) => {
        const [a, b] = [centre(g), centre(o.glyphs[k])];
        return Math.hypot(a[0] - b[0], a[1] - b[1]);
      }));
      worst = Math.max(worst, off / r.fontSize);
      report.push(`p${i + 1} ${r.text}: size ${r.fontSize.toFixed(1)} / ${o.fontSize.toFixed(1)}, rotated ${r.rotated} / ${o.rotated}, characters off by up to ${off.toFixed(1)} px`);
      if (MOKURO_HTML) {
        expect.soft(o.rotated, `${r.text}: tilted in both or in neither`).toBe(r.rotated);
      } else {
        expect.soft(r.rotated, `${r.text}: the reader draws it upright`).toBe(false);
        expect.soft(o.rotated, `${r.text}: the html draws it upright`).toBe(false);
      }
      expect.soft(Math.abs(r.fontSize - o.fontSize), `${r.text}: font size ${r.fontSize} / ${o.fontSize}`).toBeLessThanOrEqual(1);
      expect.soft(off, `${r.text}: characters in the same place`).toBeLessThanOrEqual(0.15 * r.fontSize);
    }
  }
  writeFileSync(join(OUT, 'report.txt'), report.join('\n') + '\n');
  console.log(report.join('\n'));
});
