import puppeteer from 'puppeteer';
import { fileURLToPath } from 'url';
import path from 'path';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const pages = [
  { name: 'chat', url: 'http://localhost:3000/pages/chat.html', desc: '主对话页' },
  { name: 'chat-simple', url: 'http://localhost:3000/pages/chat-simple.html', desc: '聚焦模式' },
  { name: 'chat-simple-v2', url: 'http://localhost:3000/pages/chat-simple-v2.html', desc: '聚焦模式·优化版' },
  { name: 'settings', url: 'http://localhost:3000/pages/settings.html', desc: '设置页' },
  { name: 'about', url: 'http://localhost:3000/pages/about.html', desc: '关于页' },
];

const browser = await puppeteer.launch({ headless: true });

for (const pageInfo of pages) {
  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900 });
  await page.goto(pageInfo.url, { waitUntil: 'networkidle0', timeout: 30000 });
  await page.waitForTimeout(1000);
  const filePath = path.join(__dirname, `screenshot-${pageInfo.name}.png`);
  await page.screenshot({ path: filePath, fullPage: false });
  console.log(`✅ ${pageInfo.desc} → ${filePath}`);
  await page.close();
}

await browser.close();
console.log('全部截图完成！');