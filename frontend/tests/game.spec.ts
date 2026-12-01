import { expect, test } from '@playwright/test';

test('двоє гравців завершують Classic AI після перепідключення', async ({browser, request}) => {
  const origin = 'http://127.0.0.1:5173';
  const {tokens} = await (await request.get('/api/test-fixture')).json() as {tokens:string[]};
  const host = await browser.newContext();
  const guest = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
  const errors:string[] = [];
  try {
    await host.addCookies([{name:'ai_phone_session',value:tokens[0],url:origin}]);
    await guest.addCookies([{name:'ai_phone_session',value:tokens[1],url:origin}]);
    const first = await host.newPage();
    const second = await guest.newPage();
    first.on('pageerror', error => errors.push(error.message));
    second.on('pageerror', error => errors.push(error.message));
    await first.goto('/');
    await first.getByRole('button',{name:'Створити кімнату',exact:true}).click();
    await expect(first.getByRole('heading',{name:'Кімната',exact:true})).toBeVisible();
    const code = new URLSearchParams(new URL(first.url()).hash.slice(1)).get('room');
    await second.goto('/#room=' + code);
    await second.getByRole('button',{name:'Приєднатися',exact:true}).click();
    await expect(second.getByText('Хост запустить гру для всіх.')).toBeVisible();
    await expect(first.getByText('Гравець 1',{exact:true})).toBeVisible();
    const lobbyRoster = await first.locator('.roster').boundingBox();
    const lobbyStage = await first.locator('.stage').boundingBox();
    expect(lobbyRoster!.x).toBeLessThan(lobbyStage!.x);
    if (process.env.AI_PHONE_CAPTURE === '1') {
      await first.screenshot({path:'test-results/lobby-desktop.png', fullPage:true});
    }
    await first.getByRole('button',{name:/AI Chaos/}).click();
    await expect(second.getByText('AI Chaos',{exact:true})).toBeVisible();
    await first.getByRole('button',{name:/Classic AI/}).click();
    await expect(second.getByText('Classic AI',{exact:true})).toBeVisible();
    await first.getByRole('button',{name:'Почати гру',exact:true}).click();
    await expect(second.getByRole('heading',{name:'Гра починається'})).toBeVisible();
    await first.getByLabel('Початкова фраза').fill('Видра ремонтує місяць');
    await second.getByLabel('Початкова фраза').fill('Трамвай через океан');
    await first.getByRole('button',{name:'Готово',exact:true}).click();
    await first.getByRole('button',{name:'Змінити хід'}).click();
    await expect(first.getByLabel('Початкова фраза')).toHaveValue('Видра ремонтує місяць');
    await first.getByRole('button',{name:'Готово',exact:true}).click();
    await second.getByRole('button',{name:'Готово',exact:true}).click();
    await expect(first.getByLabel('Опис для генерації')).toHaveValue('Трамвай через океан');
    await expect(second.getByLabel('Опис для генерації')).toHaveValue('Видра ремонтує місяць');
    await second.reload();
    await expect(second.getByLabel('Опис для генерації')).toHaveValue('Видра ремонтує місяць');
    for (const page of [first, second]) {
      await page.getByRole('button',{name:'Згенерувати',exact:true}).click();
      await expect(page.getByRole('img',{name:'Вибране зображення для цього ходу'})).toBeVisible();
      if (page === first && process.env.AI_PHONE_CAPTURE === '1') {
        await page.screenshot({path:'test-results/turn-desktop.png', fullPage:true});
      }
      await page.getByRole('button',{name:'Готово',exact:true}).click();
    }
    await expect(second.getByRole('heading',{name:'Фінальний показ'})).toBeVisible();
    await expect(second.getByText('Хост відкриє перший альбом.')).toBeVisible();
    await first.getByRole('button',{name:'Почати показ'}).click();
    await expect(second.locator('.chain > li')).toHaveCount(1);
    await expect(second.getByRole('img',{name:'Результат цього етапу'})).toHaveCount(0);
    await first.getByRole('button',{name:'Відкрити наступний хід'}).click();
    await expect(second.locator('.chain > li')).toHaveCount(2);
    await expect(first.locator('.album-roster [aria-current=true]')).toContainText('Гравець 0');
    await expect.poll(() => first.locator('.album-feed').evaluate(el => el.scrollTop)).toBeGreaterThan(0);
    if (process.env.AI_PHONE_CAPTURE === '1') {
      await first.screenshot({path:'test-results/album-live-desktop.png', fullPage:true});
      await second.screenshot({path:'test-results/album-live-mobile.png', fullPage:true});
    }
    await first.getByRole('button',{name:'Наступний альбом'}).click();
    await expect(second.locator('.chain > li')).toHaveCount(1);
    await first.getByRole('button',{name:'Відкрити наступний хід'}).click();
    await first.getByRole('button',{name:'Завершити показ'}).click();
    await second.getByRole('button',{name:/Гравець 1/}).click();
    await expect(second.getByRole('heading',{name:'Гравець 1'})).toBeVisible();
    await second.getByRole('button',{name:'Історія'}).click();
    await expect(second.getByRole('heading',{name:'Історія ігор'})).toBeVisible();
    await second.getByRole('button',{name:/Classic AI/}).click();
    await second.getByText('Ланцюжок 1',{exact:true}).click();
    await expect(second.getByText('Видра ремонтує місяць',{exact:true}).first()).toBeVisible();
    const overflow = await second.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    expect(overflow).toBe(false);
    expect(errors).toEqual([]);
    if (process.env.AI_PHONE_CAPTURE === '1') {
      await first.screenshot({path:'test-results/desktop.png', fullPage:true});
      await first.getByRole('button',{name:'Грати'}).click();
      await expect(first.getByRole('heading',{name:'Збирайте кімнату'})).toBeVisible();
      await first.screenshot({path:'test-results/menu-desktop.png', fullPage:true});
      await second.screenshot({path:'test-results/mobile.png'});
    }
    await first.goto('/#room=' + code);
    await expect(first.getByRole('heading', {name:'Підсумки гри'})).toBeVisible();
    await first.getByRole('button', {name:'Вийти з кімнати'}).click();
    await expect(first.getByRole('heading', {name:'Збирайте кімнату'})).toBeVisible();
    await expect(first.getByText('Ваші кімнати')).toHaveCount(0);
    await second.goto('/#room=' + code);
    await expect(second.getByRole('button', {name:'До нової гри'})).toBeVisible();
    await first.goto('/#room=' + code);
    await expect(first.getByRole('heading', {name:'Вас запросили до гри'})).toBeVisible();
    await first.getByRole('button', {name:'Приєднатися', exact:true}).click();
    await expect(first.getByRole('heading', {name:'Підсумки гри'})).toBeVisible();
    await expect(first.getByRole('button', {name:'До нової гри'})).toHaveCount(0);
  } finally {
    await host.close();
    await guest.close();
  }
});

test('вхід із клавіатури й мобільна ширина', async ({page}) => {
  await page.setViewportSize({width:360,height:800});
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Передай ідею далі'})).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Тема оформлення')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link',{name:'Увійти через Telegram'})).toBeFocused();
  await page.getByLabel('Тема оформлення').selectOption('dark');
  await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  if (process.env.AI_PHONE_CAPTURE === '1') await page.screenshot({path:'test-results/login-mobile.png'});
});
