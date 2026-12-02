import { expect, test, type Page } from '@playwright/test';

test('скріни повного маршруту гри на чотирьох', async ({ browser, request }) => {
  test.skip(process.env.AI_PHONE_CAPTURE !== '1', 'Знімки створюються за AI_PHONE_CAPTURE=1');
  const origin = 'http://127.0.0.1:5173';
  const { tokens } = await (await request.get('/api/test-fixture')).json() as { tokens: string[] };
  const contexts = await Promise.all(
    Array.from({ length: 4 }, () => browser.newContext({ viewport: { width: 1280, height: 840 } })),
  );
  const pages = await Promise.all(contexts.map(context => context.newPage()));
  const [host, guest, third, fourth] = pages;
  const names = ['Марко', 'Оля', 'Данило', 'Іра'];

  async function capture(page: Page, name: string) {
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: 'test-results/walkthrough/' + name + '.png', animations: 'disabled', fullPage: name !== '08-admin' });
  }

  try {
    await host.goto('/');
    await expect(host.getByRole('link', { name: 'Увійти через Telegram' })).toBeVisible();
    await capture(host, '01-login');

    await Promise.all(pages.map(async (page, index) => {
      await contexts[index].addCookies([{ name: 'ai_phone_session', value: tokens[index], url: origin }]);
      const result = await page.request.patch('/api/me', {
        headers: { Origin: origin },
        data: { nickname: names[index], avatar: index },
      });
      expect(result.ok()).toBe(true);
    }));
    await host.reload();
    const nickname = host.getByLabel('Ігровий нік');
    await expect(nickname).toHaveValue('Марко');
    await nickname.fill('Марко!');
    await host.getByRole('button', { name: 'Змінити аватар' }).click();
    await expect(host.locator('.entry-avatar .avatar')).toHaveClass(/avatar-1/);
    await host.getByLabel('Аватар', {exact:true}).selectOption('9');
    await expect(host.locator('.entry-avatar .avatar')).toHaveClass(/avatar-9/);
    await host.getByRole('button', { name: 'Наступний крок' }).press('Enter');
    await expect(host.getByRole('heading', { name: 'Згенеруй картинку' })).toBeVisible();
    await capture(host, '01b-start');
    await host.setViewportSize({ width: 360, height: 800 });
    const createMode = host.getByRole('radio', { name: 'Нова кімната' });
    await createMode.press('ArrowRight');
    await expect(host.getByRole('radio', { name: 'Ввести код' })).toBeChecked();
    await expect(host.getByLabel('Код кімнати')).toBeVisible();
    await expect(nickname).toHaveValue('Марко!');
    expect(await host.evaluate(() => document.documentElement.scrollWidth)).toBe(360);
    await capture(host, '01c-start-mobile');
    await host.getByRole('radio', { name: 'Ввести код' }).press('ArrowLeft');
    await expect(createMode).toBeChecked();
    await host.setViewportSize({ width: 1280, height: 840 });
    await host.getByRole('button', { name: 'Створити кімнату' }).click();
    await expect(host.getByText('Марко!', { exact: true })).toBeVisible();
    await expect(host.getByRole('heading', { name: 'Кімната', exact: true })).toBeVisible();
    const code = new URLSearchParams(new URL(host.url()).hash.slice(1)).get('room');
    expect(code).toMatch(/^[A-Z0-9]{7}$/);

    await guest.goto('/#room=' + code);
    await expect(guest.getByRole('heading',{ name:'Вас запросили до гри' })).toBeVisible();
    await guest.goto('/');
    await expect(guest.getByLabel('Код кімнати')).toHaveValue(code!);
    await third.goto('/');
    const joinMode = third.getByRole('radio', { name: 'Ввести код' });
    await joinMode.press('Space');
    await expect(joinMode).toBeChecked();
    await third.getByLabel('Код кімнати').fill(code!);
    await fourth.goto('/#room=' + code);
    for (const page of [guest, third, fourth]) {
      await page.getByRole('button', { name: 'Приєднатися', exact: true }).click();
      await expect(host.getByText(names[pages.indexOf(page)], { exact: true })).toBeVisible();
    }
    await expect(host.getByText('Данило', { exact: true })).toBeVisible();
    await expect(host.getByText('Оля', { exact: true })).toBeVisible();
    await expect(host.locator('.preset .mode-illustration')).toHaveCount(6);
    const modeSheet = await host.locator('.mode-classic').evaluate(el =>
      getComputedStyle(el).backgroundImage.match(/url\("(.*)"\)/)?.[1]
    );
    expect(modeSheet).toBeTruthy();
    expect((await host.request.get(modeSheet!)).ok()).toBe(true);
    await capture(host, '02-lobby');
    await host.setViewportSize({ width: 390, height: 844 });
    expect(await host.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await capture(host, '02c-lobby-mobile');
    await host.setViewportSize({ width: 1280, height: 840 });

    await host.getByRole('button', { name: 'Почати гру' }).click();
    await expect(host.getByRole('heading', { name: 'Гра починається' })).toBeVisible();
    await expect(host.locator('.countdown-number')).toHaveText(/^[123]$/);
    await capture(host, '02b-countdown');
    const sentences = ['Жаба дзвонить із хмари', 'Телефон намотує хмару на дріт', 'Листівка вилітає з жовтої слухавки', 'Єнот друкує газету'];
    await Promise.all(pages.map((page, index) => page.getByLabel('Початкова фраза').fill(sentences[index])));
    await capture(host, '03-writing');
    await Promise.all(pages.map(page => page.getByRole('button', { name: 'Готово', exact: true }).click()));

    await expect(host.getByLabel('Опис для генерації')).toBeVisible();
    await expect(host.locator('.round-prompt')).toHaveText(sentences[3]);
    await Promise.all(pages.map(page => page.getByLabel('Опис для генерації').fill('Ретро-телефон на яскравій листівці')));
    await capture(host, '04-generate');
    await Promise.all(pages.map(page => page.getByRole('button', { name: 'Згенерувати', exact: true }).click()));
    const result = host.getByRole('img', { name: 'Вибране зображення для цього ходу' });
    await expect(result).toBeVisible();
    await result.evaluate(img => (img as HTMLImageElement).decode());
    await capture(host, '05-result');
    await host.getByRole('button', { name: 'Далі', exact: true }).click();
    await expect(host.getByRole('button', { name: 'Змінити', exact: true })).toBeVisible();
    await capture(host, '05b-locked');
    await Promise.all(pages.slice(1).map(page => page.getByRole('button', { name: 'Далі', exact: true }).click()));

    const descriptions = ['Кольоровий телефон і жаба на листівці', 'Жовта слухавка й блакитна жаба',
      'Старий телефон із листівкою', 'Листівка з маленькою жабкою'];
    await Promise.all(pages.map((page, index) => page.getByLabel('Ваш опис').fill(descriptions[index])));
    const reference = host.getByRole('img', { name: 'Зображення з попереднього ходу' });
    await reference.evaluate(img => (img as HTMLImageElement).decode());
    await capture(host, '06-describe');
    await Promise.all(pages.map(page => page.getByRole('button', { name: 'Готово', exact: true }).click()));

    await expect(host.locator('.round-prompt')).toHaveText(descriptions[3]);
    await expect(host.getByText('Залишилось спроб: 3')).toBeVisible();
    await host.setViewportSize({ width: 390, height: 844 });
    expect(await host.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await capture(host, '06c-generate-mobile');
    await host.setViewportSize({ width: 1280, height: 840 });
    await Promise.all(pages.map(async page => {
      await page.getByLabel('Опис для генерації').fill('Листівка з жабою і старим телефоном');
      await page.getByRole('button', { name: 'Згенерувати', exact: true }).click();
      await page.getByRole('button', { name: 'Далі', exact: true }).click();
    }));

    await expect(host.getByRole('heading', { name: 'Налаштування альбому' })).toBeVisible();
    const manual = host.getByRole('radio', { name: 'Вручну' });
    await manual.press('ArrowRight');
    const automatic = host.getByRole('radio', { name: 'Автоматично' });
    await expect(automatic).toBeChecked();
    await automatic.press('ArrowLeft');
    await expect(manual).toBeChecked();
    await capture(host, '06b-album-settings');
    await host.getByRole('button', { name: 'Почати показ' }).click();
    await host.getByRole('button', { name: 'Відкрити наступний хід' }).click();
    await host.getByRole('button', { name: 'Відкрити наступний хід' }).click();
    await expect(guest.locator('.chain > li')).toHaveCount(3);
    const feed = host.locator('.album-feed');
    await feed.getByRole('img').evaluate(img => (img as HTMLImageElement).decode());
    await feed.evaluate(el => el.scrollTop = 0);
    await capture(host, '07-album');

    await host.getByRole('button', { name: 'Адмінпанель' }).click();
    await expect(host.getByText('Користувачі та запрошення', { exact: true })).toBeVisible();
    await capture(host, '08-admin');
    await host.getByRole('button', { name: 'Моделі й ліміти' }).click();
    await expect(host.getByRole('heading', { name: 'Каталог моделей' })).toBeVisible();
    await capture(host, '09-admin-models');
    await host.setViewportSize({ width: 390, height: 844 });
    expect(await host.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await capture(host, '09b-admin-models-mobile');
  } finally {
    await Promise.all(contexts.map(context => context.close()));
  }
});
