# AI Phone

Приватна українськомовна гра для компанії. Виберіть «Створити кімнату» або відкрийте запрошення. Щоб повернутися, відкрийте запрошення до тієї ж кімнати. Після виходу хоста керування отримує наступний гравець у списку. Хост вибирає режим і починає гру, а гості потрапляють у перший раунд, щойно хост її запустить. Сервер передає завдання між гравцями, а після останнього раунду хост запускає синхронний показ. У Classic AI двоє гравців проходять фразу й генерацію, троє додають опис отриманого зображення. Зі збільшенням кількості гравців генерація й опис чергуються. Хост вибирає ручний чи автоматичний показ і напрямок ходів у кожному альбомі. Автопоказ чекає на хоста між альбомами. Підтримуються Classic AI, AI Evolution, AI Chaos, Same Prompt, Guess AI та AI Battle. У Guess AI відповіді відкриваються під час показу. У Battle голоси рахуються на сервері.

## Локальний запуск

Потрібні Python 3.11+, SQLite 3.35+, uv та Node.js 22.12+ або 24 LTS.

```powershell
Copy-Item .env.example .env
uv sync --locked
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --ws-max-size 4096 --no-access-log
```

У другому терміналі з кореня репозиторію:

```powershell
npm ci --prefix frontend
npm run dev --prefix frontend
```

Відкрийте [http://127.0.0.1:5173](http://127.0.0.1:5173). Для звичайної гри потрібні налаштований Telegram Login, схвалені учасники та хоча б одна модель. Тести піднімають окремий loopback-сервер із тимчасовими даними й тестовим провайдером.

## Telegram Login

1. У [@BotFather](https://t.me/botfather) створіть або оберіть бота. У мініапці відкрийте **Login Widget**, додайте HTTPS origin та точний callback `https://ваш-домен/api/auth/callback`.
2. Скопіюйте Client ID і Client Secret у `AI_PHONE_TELEGRAM_CLIENT_ID` та `AI_PHONE_TELEGRAM_SECRET`. Використовується стандартний підпис RS256. Для локального браузера зареєструйте його callback, якщо BotFather дозволяє цей origin. Інакше перевіряйте вхід через власний HTTPS origin.
3. Укажіть числовий Telegram ID першого адміністратора у `AI_PHONE_ADMIN_TELEGRAM_ID`. Права надаються після входу з відповідним підписаним Telegram ID.
4. Решта нових акаунтів отримують статус очікування. Схваліть їх в адмінпанелі або видайте одноразове посилання на 24 години. Підтвердження через Telegram не імпортує аватар, номер телефону чи username у профіль гри.

Авторизація використовує серверний обмін коду з PKCE S256, одноразовий state, прив'язку до браузера й перевірку nonce та JWT. Деталі реєстрації URL та claims описані в [документації Telegram Login](https://core.telegram.org/bots/telegram-login).

## Налаштування оточення

Префікс усіх змінних `AI_PHONE_`. У прикладі `.env.example` є повний перелік.

| Змінні після префікса | Значення |
| --- | --- |
| `NAME` | Назва у фронтенді й конфігурації бекенду |
| `START_COUNTDOWN` | Відлік перед першим ходом, від 0 до 10 секунд. Стандартно 3 |
| `ORIGIN`, `PRODUCTION`, `DATA` | Для VPS задайте HTTPS origin без кінцевого слеша, `true` та `/var/lib/ai-phone` |
| `TELEGRAM_CLIENT_ID`, `TELEGRAM_SECRET`, `ADMIN_TELEGRAM_ID` | Обов'язкові на VPS |
| `CF_ACCOUNT`, `CF_TOKEN`, `CF_FREE_PLAN` | Account ID і [Workers AI API token](https://developers.cloudflare.com/workers-ai/get-started/rest-api/). Лише для підтвердженого плану Workers Free встановіть `CF_FREE_PLAN=true` |
| `MODELSCOPE_TOKEN`, `MODELSCOPE_OUTPUT_HOSTS`, `MODELSCOPE_QWEN` | [Токен ModelScope](https://modelscope.cn/my/myaccesstoken) і JSON-масив точних перевірених хостів для файлів із відповіді. Увімкніть Qwen після підтвердження API-Inference для свого акаунта |
| `HORDE_KEY`, `HORDE_CONTACT` | [Ключ AI Horde](https://aihorde.net/register) і контакт інтеграції для Client-Agent |
| `OVH_TOKEN` | Токен [OVHcloud AI Endpoints](https://www.ovhcloud.com/en/public-cloud/ai-endpoints/) |
| `MODAL_URL`, `MODAL_KEY`, `MODAL_SECRET` | Приватний HTTPS endpoint Z-Image Turbo й пара Modal Proxy Token |
| `MODAL_SDXL_URL`, `MODAL_DREAMSHAPER_URL` | Endpoint кожної додаткової Modal-моделі після її окремого розгортання |
| `DISK_LIMIT_MB` | Локальний ліміт сховища з резервом на активні запити, початково 2048 MiB |
| `DEEPL_FREE_KEY` | Необов'язковий [ключ DeepL API Free](https://developers.deepl.com/docs/getting-started/auth). Вмикає явний переклад українського промпта на англійську за вибором гравця. Оригінал і переклад зберігаються окремо |

Секрети потрібні лише бекенду. Налаштовані провайдери отримують промпт гравця. Для редагування Cloudflare також отримує попереднє зображення. AI Horde працює через спільнотні воркери. Врахуйте це, перш ніж дозволяти провайдера в приватній кімнаті.

## Каталог і витрати

| Моделі | Контракт і обмеження |
| --- | --- |
| FLUX Klein, FLUX Schnell | Workers AI REST. Klein отримує multipart із розміром 768×768 та підтримує редагування. Schnell отримує JSON із 4 кроками та використовує провайдерський розмір. [Klein](https://developers.cloudflare.com/workers-ai/models/flux-2-klein-4b/), [Schnell](https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/), [тарифи Cloudflare](https://developers.cloudflare.com/workers-ai/platform/pricing/) |
| Z-Image, Qwen Image | ModelScope API-Inference, асинхронний статус і захищене завантаження з дозволеного хоста. Z-Image Turbo підтверджено публічною карткою API. Доступ до Qwen залежить від акаунта. [Z-Image](https://www.modelscope.cn/models/Tongyi-MAI/Z-Image-Turbo), [Qwen Image](https://www.modelscope.cn/models/Qwen/Qwen-Image) |
| Z-Image Turbo, SDXL Turbo, DreamShaper | Окремі приватні Modal endpoints. Моделі доступні після налаштування відповідних URL, Proxy Token і ненульового резерву в адмінпанелі |
| Stable Diffusion | AI Horde, модель `stable_diffusion`. Швидкість залежить від черги й наявних воркерів. [API AI Horde](https://aihorde.net/api/) |
| SDXL | OVHcloud, модель `stable-diffusion-xl-base-v10`. Картка провайдера позначає її як Free. [Контракт OVHcloud](https://www.ovhcloud.com/asia/public-cloud/ai-endpoints/catalog/stable-diffusion-xl/) |

Cloudflare документує спільну безкоштовну квоту 10 000 neurons за добу і скидання о 00:00 UTC. Для Schnell оприлюднено 4,8 neurons за тайл 512×512 і 9,6 за крок. Чотири кроки та чотири тайли за такою формулою коштують 57,6 neurons. У платній конфігурації проєкт резервує 660 мікродоларів за запит Schnell. Для Klein оприлюднено 26,05 neurons за вихідний тайл і 5,37 за вхідний. За підрахунком повних тайлів, вихід 512×512 коштує 26,05 neurons, а 768×768 і 1024×1024 по 104,2 neurons. Редагування з вхідним 768×768 додає ще 21,48 neurons. В адмінпанелі можна уточнити резерв за вашими параметрами та фактичними нарахуваннями. Спільна квота Cloudflare, зовнішні запити до акаунта й фактичні рахунки не синхронізуються з SQLite.

Новий проєкт має місячний бюджет 0. В адмінпанелі можна задати ліміти на добу та місяць, користувача, кімнату, модель, провайдера, кількість паралельних запитів і бюджет у мікродоларах. Запити, зокрема технічно невдалі, резервують бюджет перед відправленням. Ліміт спроб у кімнаті застосовується до успішно отриманих варіантів. Після неоднозначного таймауту сервер не повторює запит автоматично. Окремі платформи мають власну статистику, білінг та обмеження.

У **Порівняти моделі** можна явно підтвердити до трьох генерацій з однаковим промптом. Перевірка проходить через цей самий Gateway і спільні квоти. Побічна діагностика каталогу не запускає GPU. OVHcloud увійшов у цільовий каталог. Pollinations не потрібен для обраного набору. [Pollinations API](https://gen.pollinations.ai/)

## Modal

Працюйте з `inference/modal` на машині адміністратора, де вже налаштовано Modal CLI credentials. GPU і PyTorch встановлюються всередині образу Modal. Ці команди можуть створити ресурси й використати кредити Modal.

```bash
cd inference/modal
uv sync --locked
uv run modal run serve.py
uv run modal deploy serve.py
```

`modal run` викликає підготовку ваг у Volume на CPU. Команда deploy видасть URL. Створіть [Proxy Token](https://modal.com/docs/guide/webhook-proxy-auth) і внесіть endpoint, key та secret у серверне оточення. Для smoke test підтвердьте один запит у адмінпанелі після налаштування бюджету. За потреби додатковий endpoint розгортається тими самими командами з `AI_PHONE_INFERENCE_MODEL=sdxl-turbo` або `dreamshaper`.

`AI_PHONE_INFERENCE_SIZE` початково 512, `AI_PHONE_INFERENCE_STEPS` початково 9 / 2 / 4 відповідно. За замовчуванням один L4-контейнер на розгорнуту модель, нуль теплих контейнерів, idle 60 с. `AI_PHONE_INFERENCE_IDLE` та `AI_PHONE_INFERENCE_MAX_CONTAINERS` змінюють ці значення при розгортанні. Для Z-Image Turbo використано BF16 і model CPU offload, для додаткових моделей FP16. HTTP endpoint обробляє один промпт за виклик. Міжкористувацький batch не ввімкнено, його ефект на L4 потребує замірів. [Modal cold starts](https://modal.com/docs/guide/cold-start)

Для власного Z-Image Turbo зафіксовано Apache-2.0 revisions бази та енкодера. Енкодер завантажується як `Qwen3Model` окремо, а в pipeline зберігається tokenizer базової моделі. Збігаються прихований розмір, кількість шарів, голови уваги, словник та RoPE theta. Ваги завантажуються лише із safetensors, виконання коду з репозиторіїв моделей вимкнене. SDXL Turbo використовує окремі [умови Stability AI](https://huggingface.co/stabilityai/sdxl-turbo/blob/71153311d3dbb46851df1931d3ca6e939de83304/LICENSE). DreamShaper 8 та LCM LoRA мають окремі OpenRAIL-умови. Перевірку живого GPU, якості мемів, холодного старту й фактичного білінгу ще потрібно виконати. [Базова модель](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo/tree/f332072aa78be7aecdf3ee76d5c247082da564a6), [енкодер](https://huggingface.co/BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1/tree/f3b6fc678771ca5a983c9dd4d5946f666c14c467), [DreamShaper](https://huggingface.co/Lykon/dreamshaper-8), [LCM](https://huggingface.co/latent-consistency/lcm-lora-sdv1-5)

Задайте місячний application budget і консервативний резерв на кожну Modal-модель. Додайте [spend limit у Modal](https://modal.com/docs/guide/spend-limits). Локальний бюджет обмежує суму резервів, а не суму рахунку Modal. Таймер і статистика inference не включають усі нарахування за підготовку образу, холодний старт, CPU, RAM та idle. [Тарифи Modal](https://modal.com/pricing)

## Розгортання Linux VPS

Потрібні systemd, чинний reverse proxy (Nginx або Caddy), DNS для ігрового домену, HTTPS на проксі та системний Python 3.11+ у `/usr/bin/python3`. Використайте uv, доступний адміністратору під час встановлення. Зберіть вебклієнт у середовищі збірки. Скопіюйте checkout і `frontend/dist` у `/var/www/ai-phone` без локальної БД, секретів, `.venv` і `node_modules`. Якщо використовуєте готовий VPS-архів, розпакуйте його в `/var/www/ai-phone` і почніть із команд для VPS, оскільки клієнт уже зібраний.

```bash
npm ci --prefix frontend
npm run build --prefix frontend

# На VPS після копіювання зібраного checkout.
sudo useradd --system --home-dir /var/lib/ai-phone --shell /usr/sbin/nologin ai-phone
sudo install -d -m 0700 -o ai-phone -g ai-phone /var/lib/ai-phone
cd /var/www/ai-phone
sudo uv sync --locked --no-dev --no-install-project --python /usr/bin/python3 --no-managed-python
sudo test -e .env || sudo install -m 0640 -o root -g ai-phone .env.example .env
sudoedit /var/www/ai-phone/.env
```

Задайте `AI_PHONE_PRODUCTION=true`, `AI_PHONE_ORIGIN=https://ваш-домен`, `AI_PHONE_DATA=/var/lib/ai-phone`, Telegram credentials та потрібні ключі провайдерів. Власник файлів програми має відрізнятися від користувача сервісу. Nginx роздає тільки `/var/www/ai-phone/frontend/dist`. Корінь проєкту з `.env` поза вебкоренем. Тримайте `.env` із правами `0640` і власником `root:ai-phone`. Користувачу проксі потрібні читання `frontend/dist` і доступ до `127.0.0.1:8766`. Перевірте, що цей порт вільний. Якщо треба змінити його, оновіть unit і обраний проксі одночасно.

```bash
sudo systemd-run --wait --pipe --uid=ai-phone --gid=ai-phone \
  --working-directory=/var/www/ai-phone --property=EnvironmentFile=/var/www/ai-phone/.env \
  /var/www/ai-phone/.venv/bin/alembic upgrade head
sudo install -m 0644 deploy/ai-phone.service /etc/systemd/system/ai-phone.service
sudo systemd-analyze verify /etc/systemd/system/ai-phone.service
sudo systemctl daemon-reload
sudo systemctl enable --now ai-phone
sudo systemctl status ai-phone --no-pager
curl --fail --retry 12 --retry-connrefused http://127.0.0.1:8766/health/ready
sudo journalctl -u ai-phone -n 100 --no-pager
```

Для Nginx підключіть `deploy/nginx-ai-phone.conf` всередині окремого HTTPS-блока `server` для ігрового домену з чинними TLS-сертифікатами. Підставте той самий домен у CSP і `AI_PHONE_ORIGIN`. Фрагмент містить маршрути для API, readiness і WebSocket. У Cloudflare → DNS додайте `A`-запис для ігрового домену на IPv4 VPS. Для першої перевірки можна залишити `DNS only`. Якщо вмикаєте проксі Cloudflare, використовуйте `Full (strict)` із чинним TLS-сертифікатом Nginx. Налаштовуйте цей режим з урахуванням інших сайтів у зоні. [DNS](https://developers.cloudflare.com/dns/manage-dns-records/how-to/create-dns-records/) · [Full (strict)](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/)

```bash
sudo nginx -t
sudo systemctl reload nginx
curl --fail https://your-game-domain/health/ready
```

Для Caddy замініть `game.example.com` в обох рядках `deploy/Caddyfile`. Додайте цей блок до чинної конфігурації та перевірте синтаксис перед reload.

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl --fail https://your-game-domain/health/ready
```

Бекенд прив'язаний до 127.0.0.1. Ліміт паралельності Uvicorn включає відкриті WebSocket. Для production потрібен один worker, бо присутність, сповіщення та виконання задач живуть у пам'яті процесу. Кімнати, результати, голоси, сесії та квоти зберігає SQLite WAL. На рестарті незавершені генерації позначаються невдалими, а дедлайни гри залишаються чинними.

### Оновлення та резервні копії

Зберіть нові статичні файли й зробіть резервну копію до міграції. Зупиніть сервіс, оновіть checkout, синхронізуйте lockfile, повторіть міграцію через transient unit та запустіть сервіс. Перегляньте журнал і перевірте readiness.

Для узгодженої копії БД і зображень під час короткого вікна обслуговування:

```bash
sudo systemctl stop ai-phone
sudo install -d -m 0700 /var/backups/ai-phone
sudo tar -C /var/lib -czf /var/backups/ai-phone/game-$(date +%F-%H%M%S).tar.gz ai-phone
sudo systemctl start ai-phone
```

Резервні копії містять приватний контент. Шифруйте копії перед перенесенням. Зберігайте `/var/www/ai-phone/.env` в окремому захищеному сховищі. Для відновлення спочатку розпакуйте архів у порожній каталог на staging, перевірте `PRAGMA integrity_check`, міграції, відкриття історії та її зображень. У production зупиніть сервіс, відкладіть чинний каталог стану, встановіть перевірену копію з власником `ai-phone:ai-phone`, перевірте readiness та журнал після запуску.

## Тести та супровід

```bash
uv run pytest -q
uv run ruff check
uv run ruff format --check
uv run pip-audit --local
npm run check --prefix frontend
npm run build --prefix frontend
npm audit --prefix frontend
cd frontend
npx playwright install chromium
npm run e2e
cd ..
uv run python -m benchmarks.load --players 5 20 50 100
```

Для вже встановленого Chromium можна задати `AI_PHONE_BROWSER_PATH`. Навантажувальний тест піднімає окремі тимчасові сервери, використовує тестову авторизацію та симулює підключення, запис текстових ходів і перехід раунду. У сценарії зі 100 гравцями працюють дві кімнати. Це короткий тест на loopback без AI-інференсу. Його результати не встановлюють пропускну здатність конкретного VPS.

| Клієнтів | Отримали наступний раунд | p95 підключення, мс | p95 запису ходу, мс | Пік RSS, MiB | Середній CPU, % одного ядра |
| --- | --- | --- | --- | --- | --- |
| 5 | 5 | 81,5 | 41,6 | 95,0 | 61,5 |
| 20 | 20 | 126,7 | 157,0 | 99,3 | 72,4 |
| 50 | 50 | 360,8 | 572,7 | 108,8 | 64,6 |
| 100 | 100 | 514,1 | 813,8 | 122,8 | 70,9 |

Показники одного локального прогону під Windows, паралельно з браузерними та backend-перевірками. RSS включає launcher та процес застосунку.

Новий провайдер отримує власний метод у `app/gateway.py`, опис контракту, secret у `app/config.py` та тести з HTTP MockTransport. Нову модель додайте в каталог шлюзу з реальним ID, можливостями та тарифним резервом. Для асинхронних API використовуйте перевірку статусу в межах дедлайну й скасування, якщо провайдер має підтверджений endpoint. Відмову через правила контенту показуємо гравцю без пересилання промпта іншому провайдеру.

Сервер віддає клієнту тільки його поточне завдання. Для зображень повторно перевіряються сесія, учасник, гра та етап. Приєднання лімітоване за акаунтом та IP, зміни проходять перевірку Origin, приватні відповіді повертаються з `no-store`. Завершені ігри за замовчуванням зберігаються 30 днів. Для системного моніторингу є `/health/live`, `/health/ready`, журнал генерацій, показники затримки й аудит адміністративних дій.

## Джерела механіки та межі перевірки

Публічні матеріали підтверджують коротку появу AI-режиму у Gartic Phone Beta. Точні таймери, політика повторів і синхронізація фіналу з доступного опису не підтвердилися. У AI Phone порядок передачі циклічний, дедлайн контролює сервер, показ відкриває ланцюжки послідовно. [Опис появи та видалення режиму](https://www.pcgamer.com/games/puzzle/the-game-thats-all-about-drawing-and-creativity-gartic-phone-adds-and-then-swiftly-removes-an-ai-mode-in-a-straight-up-slap-in-the-face-to-any-and-all-artists/)

Локально перевіряються контракти інтеграцій і механіка з контрольованими відповідями. Живий Telegram Login, реальні квоти/відповіді всіх AI-провайдерів, Modal GPU і розгортання на Linux VPS потребують перевірки з акаунтами власника.
