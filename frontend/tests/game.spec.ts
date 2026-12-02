import { expect, test } from '@playwright/test';

test('двоє гравців завершують Класику після перепідключення', async ({browser, request}) => {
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
    await first.getByRole('button',{name:/Хаос/}).click();
    await expect(second.getByText('Хаос',{exact:true})).toBeVisible();
    const imageFirst = first.getByRole('button',{name:/^Класика з картинки/});
    await imageFirst.press('Enter');
    await expect(imageFirst).toHaveAttribute('aria-pressed', 'true');
    await expect(second.getByText('Класика з картинки',{exact:true})).toBeVisible();
    await first.getByRole('button',{name:/^Класика Фраза/}).click();
    await expect(second.getByText('Класика',{exact:true})).toBeVisible();
    await first.getByRole('button',{name:'Почати гру',exact:true}).click();
    await expect(second.getByRole('heading',{name:'Гра починається'})).toBeVisible();
    const accountTab = await host.newPage();
    await accountTab.goto('/');
    await expect(accountTab.getByLabel('Ігровий нік')).toBeDisabled();
    await accountTab.getByRole('button', {name:'Профіль'}).click();
    await expect(accountTab.getByLabel('Ігровий нік')).toBeDisabled();
    await expect(accountTab.getByLabel('Аватар', {exact:true})).toBeEnabled();
    await accountTab.close();
    await first.getByLabel('Початкова фраза').fill('Видра ремонтує місяць');
    await second.getByLabel('Початкова фраза').fill('Трамвай через океан');
    await first.getByRole('button',{name:'Готово',exact:true}).click();
    const change = first.getByRole('button',{name:'Змінити',exact:true});
    await expect(change).toBeFocused();
    await expect(first.locator('.turn-work')).toHaveAttribute('inert', '');
    await change.press('Enter');
    await expect(first.getByLabel('Початкова фраза')).toBeFocused();
    await expect(first.getByLabel('Початкова фраза')).toHaveValue('Видра ремонтує місяць');
    await first.getByRole('button',{name:'Готово',exact:true}).click();
    await second.getByRole('button',{name:'Готово',exact:true}).click();
    await expect(first.locator('.round-prompt')).toHaveText('Трамвай через океан');
    await expect(first.getByLabel('Модель', {exact:true}).locator('option')).toHaveText(['FLUX Klein', 'FLUX Schnell']);
    await expect(second.locator('.round-prompt')).toHaveText('Видра ремонтує місяць');
    await second.reload();
    await expect(second.locator('.round-prompt')).toHaveText('Видра ремонтує місяць');
    await expect(second.getByLabel('Опис для генерації')).toHaveValue('');
    for (const page of [first, second]) {
      await expect(page.getByText('Залишилось спроб: 3')).toBeVisible();
      await page.getByLabel('Опис для генерації').fill('Яскрава листівка про космос');
      await page.getByRole('button',{name:'Згенерувати',exact:true}).click();
      await expect(page.getByRole('img',{name:'Вибране зображення для цього ходу'})).toBeVisible();
      await expect(page.getByText('Залишилось спроб: 2')).toBeVisible();
      if (page === first && process.env.AI_PHONE_CAPTURE === '1') {
        await page.screenshot({path:'test-results/turn-desktop.png', fullPage:true});
      }
      await page.getByRole('button',{name:'Далі',exact:true}).click();
      if (page === first) {
        await expect(change).toBeVisible();
        await expect(first.locator('.creation-canvas img')).toBeVisible();
        await expect(first.locator('.turn-work')).toHaveAttribute('inert', '');
        await change.click();
        await expect(first.getByLabel('Опис для генерації')).toHaveValue('Яскрава листівка про космос');
        await expect(first.getByText('Залишилось спроб: 2')).toBeVisible();
        await first.getByRole('button',{name:'Далі',exact:true}).click();
      }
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
    await second.getByRole('button',{name:/Класика/}).click();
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

test('Класика з картинки починається генерацією і передає картинку для здогадки', async ({browser, request}) => {
  const origin = 'http://127.0.0.1:5173';
  const {tokens} = await (await request.get('/api/test-fixture')).json() as {tokens:string[]};
  const contexts = await Promise.all([8, 9].map(async index => {
    const context = await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
    await context.addCookies([{name:'ai_phone_session',value:tokens[index],url:origin}]);
    return context;
  }));
  try {
    const [host, guest] = await Promise.all(contexts.map(context => context.newPage()));
    await host.goto('/');
    await host.getByRole('button', {name:'Створити кімнату',exact:true}).click();
    const preset = host.getByRole('button', {name:/^Класика з картинки/});
    await preset.click();
    await expect(preset).toHaveAttribute('aria-pressed', 'true');
    await guest.goto(host.url());
    await guest.getByRole('button', {name:'Приєднатися',exact:true}).click();
    await expect(guest.getByText('Класика з картинки', {exact:true})).toBeVisible();
    await host.getByRole('button', {name:'Почати гру',exact:true}).click();
    for (const page of [host, guest]) {
      const prompt = page.getByLabel('Опис для генерації');
      await expect(prompt).toHaveValue('');
      await prompt.fill('Видра варить борщ');
      await page.getByRole('button', {name:'Згенерувати',exact:true}).click();
      await page.getByRole('button', {name:'Далі',exact:true}).click();
    }
    await expect(guest.getByRole('heading', {name:'Вгадайте фразу'})).toBeVisible();
    await expect(guest.getByRole('img', {name:'Зображення з попереднього ходу'})).toBeVisible();
    await expect(guest.getByLabel('Ваш опис')).toBeVisible();
  } finally {
    await Promise.all(contexts.map(context => context.close()));
  }
});

test('вхід із клавіатури й мобільна ширина', async ({page}) => {
  await page.setViewportSize({width:360,height:800});
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Передай ідею далі'})).toBeVisible();
  await page.keyboard.press('Tab');
  const sound = page.getByRole('button', { name: 'Звукові ефекти' });
  await expect(sound).toBeFocused();
  await sound.press('Space');
  await expect(sound).toHaveAttribute('aria-pressed', 'false');
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Тема оформлення')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link',{name:'Увійти через Telegram'})).toBeFocused();
  await page.getByLabel('Тема оформлення').selectOption('dark');
  await page.reload();
  await expect(sound).toHaveAttribute('aria-pressed', 'false');
  await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
  if (process.env.AI_PHONE_CAPTURE === '1') await page.screenshot({path:'test-results/login-mobile.png'});
});
