<script lang="ts">
  import { onMount } from 'svelte';
  import { api, ApiError, collage, imageUrl, modes, phases, statuses, type Config, type HistoryRow, type ProfileUser, type Room, type SavedGame } from './api';
  import Settings from './RoomSettings.svelte';
  import Chain from './Chain.svelte';
  import Admin from './Admin.svelte';
  import partyPhone from './assets/party-phone.webp';
  import { gameSounds } from './sounds';

  const defaults: Config = {mode:'classic',capacity:20,stages:20,attempts:3,topic:'',
    write_seconds:45,image_seconds:120,vote_seconds:30,models:[]};
  let screen = $state('menu');
  let brand = $state('AI Phone');
  let login = $state(false);
  let loading = $state(true);
  let user = $state<ProfileUser>();
  let room = $state<Room>();
  let history = $state<HistoryRow[]>([]);
  let saved = $state<SavedGame>();
  let config = $state<Config>({...defaults});
  let profile = $state({nickname:'',avatar:0});
  let entryName = $state('');
  let entryAvatar = $state(0);
  let guideIndex = $state(0);
  let joinByCode = $state(false);
  const entryScreen = $derived(!loading && (!user || (user.status === 'approved' && screen === 'menu')));
  const avatars = ['Жабка', 'Капібара', 'Голуб', 'Кролик', 'Рудий кіт', 'Гусак', 'Порося', 'Акула', 'Єнот', 'Руда панда'];
  const textLimit = 1000;
  const guide = [
    ['Вигадай фразу', 'Кожен пише коротку фразу й передає її іншому гравцеві.'],
    ['Згенеруй картинку', 'Вибери модель і перетвори чужу фразу на зображення.'],
    ['Опиши побачене', 'Якщо граєте втрьох або більше, опиши чужу картинку своїми словами.'],
    ['Подивись альбоми', 'Хост відкриває ходи по черзі. Порівняйте, з чого все почалося і чим закінчилося.'],
  ];
  let online = $state(false);
  let theme = $state(localStorage.getItem('ai-phone-theme') ?? 'auto');
  let soundOn = $state(localStorage.getItem('ai-phone-sound') !== 'off');
  const sounds = gameSounds();
  const link = new URLSearchParams(location.hash.slice(1));
  const invite = link.get('invite') ?? '';
  const invitation = roomLinkCode();
  if (invitation) sessionStorage.setItem('ai-phone-room-invite', invitation);
  const initialRoom = sessionStorage.getItem('ai-phone-room-invite') ?? '';
  let inviteRoom = $state(initialRoom);
  let joinCode = $state(initialRoom);
  let draft = $state('');
  let modelId = $state('');
  let translate = $state(false);
  let now = $state(Date.now()/1000);
  let error = $state('');
  let notice = $state('');
  let busy = $state(false);
  let cancelSocket: (() => void) | undefined;
  let activeCode = '';
  let turnKey = '';
  let offset = 0;
  let sequence = 0;
  let selectedChain = $state(0);
  let albumAuto = $state(false);
  let albumReverse = $state(false);
  let workArea = $state<HTMLDivElement>();
  let changeButton = $state<HTMLButtonElement>();
  let editor = $state<HTMLTextAreaElement>();
  let focusChange = $state(false);
  let focusEditor = $state(false);
  let warnedTurn = '';
  const available = $derived(room?.models.filter(m =>
    ['available','cold'].includes(m.status) && (room?.phase !== 'editing' || m.editing)) ?? []);
  const seconds = $derived(room?.deadline ? Math.max(0, Math.ceil(room.deadline - now - offset)) : 0);
  const isHost = $derived(room?.host === user?.id);
  const waitingJob = $derived(room?.job?.state === 'queued' || room?.job?.state === 'running');

  onMount(() => {
    const timer = setInterval(() => now = Date.now()/1000, 300);
    function followRoomLink() {
      const code = roomLinkCode();
      if (!code || code === activeCode || code === inviteRoom) return;
      cancelSocket?.();
      activeCode = '';
      room = undefined;
      screen = 'menu';
      inviteRoom = code;
      joinCode = code;
      sessionStorage.setItem('ai-phone-room-invite', code);
      void boot();
    }
    window.addEventListener('hashchange', followRoomLink);
    void boot();
    return () => {
      clearInterval(timer);
      cancelSocket?.();
      window.removeEventListener('hashchange', followRoomLink);
      void sounds.close()?.catch(reportAudioError);
    };
  });
  $effect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem('ai-phone-theme', theme); });
  $effect(() => {
    if (room?.turn && !room.turn.done && room.phase !== 'voting' && seconds === 5 && warnedTurn !== turnKey) {
      warnedTurn = turnKey;
      playSound('hurry');
    }
  });
  $effect(() => {
    if (focusChange && changeButton && !busy) {
      changeButton.focus();
      focusChange = false;
    }
    if (focusEditor && editor && room?.turn && !room.turn.done) {
      editor.focus();
      focusEditor = false;
    }
  });

  function reportAudioError(error: unknown) {
    console.warn('Звук AI Phone недоступний', error);
  }
  function unlockSound() {
    if (soundOn) void sounds.enable().catch(reportAudioError);
  }
  function toggleSound() {
    soundOn = !soundOn;
    localStorage.setItem('ai-phone-sound', soundOn ? 'on' : 'off');
    if (soundOn) void sounds.enable().then(() => playSound('result')).catch(reportAudioError);
    else sounds.mute();
  }
  function playSound(cue: Parameters<typeof sounds.play>[0]) {
    if (soundOn && !document.hidden) sounds.play(cue);
  }

  function roomLinkCode() {
    const code = new URLSearchParams(location.hash.slice(1)).get('room')?.toUpperCase();
    return code && /^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{7}$/.test(code) ? code : '';
  }

  async function boot() {
    loading = true;
    try {
      const info = await api<{name:string;login:boolean}>('/info');
      brand = info.name;
      document.title = brand;
      login = info.login;
      user = await api<ProfileUser>('/me').catch((e:unknown) => {
        if (e instanceof ApiError && e.status === 401) return undefined;
        throw e;
      });
      if (user?.status === 'approved') {
        entryName = user.nickname;
        entryAvatar = user.avatar;
        if (inviteRoom) {
          const code = inviteRoom;
          const existing = await api<Room>('/rooms/' + encodeURIComponent(code)).catch((e: unknown) => {
            if (e instanceof ApiError && e.status === 404) return undefined;
            throw e;
          });
          if (existing && inviteRoom === code) openRoom(code);
        }
      }
    } catch (e) { showError(e); }
    finally { loading = false; }
  }
  function showError(e: unknown) { error = e instanceof Error ? e.message : 'Запит не виконано'; }
  async function run(work: () => Promise<void>) {
    if (busy) return;
    busy = true;
    error = '';
    notice = '';
    try { await work(); } catch (e) { showError(e); } finally { busy = false; }
  }
  function openRoom(code: string) {
    cancelSocket?.();
    sessionStorage.removeItem('ai-phone-room-invite');
    inviteRoom = '';
    joinCode = '';
    activeCode = code;
    room = undefined;
    config = {...defaults};
    const revision = ++sequence;
    screen = 'room';
    online = false;
    window.history.replaceState(null, '', '#room=' + code);
    let stopped = false;
    let delay = 500;
    let retry: ReturnType<typeof setTimeout>;
    let heartbeat: ReturnType<typeof setInterval>;
    let socket: WebSocket;
    function connect() {
      if (stopped) return;
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
      socket = new WebSocket(protocol + '//' + location.host + '/ws/' + code);
      socket.onmessage = (event) => {
        if (stopped || sequence !== revision) return;
        delay = 500;
        online = true;
        const next = JSON.parse(event.data) as Room;
        if (room && next.version < room.version) return;
        const receivedAt = Date.now() / 1000;
        offset = next.now - receivedAt;
        now = receivedAt;
        if (next.phase === 'lobby' && next.settings.mode !== room?.settings.mode) {
          config.mode = next.settings.mode;
        }
        const key = [code,next.game,next.stage,next.phase].join('/');
        const before = room;
        const currentFocus = document.activeElement;
        if (turnKey !== key) {
          if (before && next.phase !== 'lobby') playSound(next.phase === 'revealing' ? 'album' : 'round');
          turnKey = key;
          focusChange = false;
          focusEditor = false;
          if (next.phase === 'finished') selectedChain = 0;
          const variants = next.turn?.variants;
          const previousDraft = variants?.find(variant => variant.id === next.turn?.selected) ?? variants?.at(-1);
          const ownPrompt = next.settings.mode === 'classic' || next.settings.mode === 'classic-image';
          draft = next.turn?.text ?? previousDraft?.prompt ?? (ownPrompt ? '' : next.prompt ?? '');
          if (next.phase === 'revealing') {
            albumAuto = false;
            albumReverse = false;
          }
          translate = false;
          if (next.phase === 'lobby') config = structuredClone(next.settings);
        } else if (before?.turn && next.turn && before.turn.done !== next.turn.done) {
          if (next.turn.done) {
            focusChange = next.phase !== 'voting' &&
              (!!workArea?.contains(currentFocus) || currentFocus === document.body);
          }
        } else if (before && next.job?.state === 'success' &&
          (before.job?.id !== next.job.id || before.job?.state !== 'success')) {
          playSound('result');
        } else if (before?.phase === 'revealing' && next.phase === 'revealing' &&
          (next.reveal !== before.reveal || next.chains?.[next.reveal ?? 0]?.length !== before.chains?.[before.reveal ?? 0]?.length)) {
          playSound('result');
        }
        const choices = next.models.filter(m => ['available','cold'].includes(m.status) &&
          (next.phase !== 'editing' || m.editing));
        if (!choices.some(m => m.id === modelId)) modelId = (choices.find(m => m.preferred) ?? choices[0])?.id ?? '';
        room = next;
      };
      socket.onopen = () => { heartbeat = setInterval(() => socket.send('ping'), 20000); };
      socket.onclose = () => {
        clearInterval(heartbeat);
        if (stopped) return;
        online = false;
        void api<Room>('/rooms/' + code).catch((e: unknown) => {
          if (stopped) return;
          if (e instanceof ApiError && [401,403,404].includes(e.status)) {
            showError(e);
            sequence++;
            cancelSocket?.();
            activeCode = '';
            screen = 'menu';
            room = undefined;
            void boot();
          }
        });
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 10000);
      };
    }
    cancelSocket = () => { stopped = true; clearTimeout(retry); clearInterval(heartbeat); socket?.close(); };
    connect();
  }
  async function go(target: string) {
    if (user && ['menu', 'profile'].includes(target)) {
      user = await api<ProfileUser>('/me');
      if (!user.can_rename) entryName = user.nickname;
    }
    sequence++;
    cancelSocket?.();
    activeCode = '';
    room = undefined;
    turnKey = '';
    screen = target;
    if (location.hash) window.history.replaceState(null, '', location.pathname);
    if (target === 'menu') joinByCode = false;
    if (target === 'history') { saved = undefined; history = await api<HistoryRow[]>('/history'); }
    if (target === 'profile' && user) profile = {nickname:user.nickname, avatar:user.avatar};
  }
  async function act(kind: string, fields: object = {}) {
    const active = room;
    const actingTurn = turnKey;
    if (!active || !online) return;
    await run(async () => {
      await api('/rooms/' + active.code + '/action', 'POST', {
        kind, game:active.game, stage:active.stage, version:active.version, ...fields,
      });
      if (kind === 'resume' && actingTurn === turnKey) focusEditor = true;
      if (['text', 'confirm', 'vote'].includes(kind)) playSound('ready');
      if (kind === 'leave') await go('menu');
    });
  }
  const navig = (target: string) => run(() => go(target));
  async function saveEntryIdentity() {
    const nickname = entryName.trim();
    if (!nickname) throw new Error('Введіть ігровий нік');
    if (user && (user.nickname !== nickname || user.avatar !== entryAvatar)) {
      user = await api<ProfileUser>('/me', 'PATCH', {nickname, avatar:entryAvatar});
      entryName = user.nickname;
    }
  }
  async function join() {
    const code = joinCode.trim().toUpperCase();
    await run(async () => {
      await saveEntryIdentity();
      const data = await api<{code:string}>('/rooms/' + encodeURIComponent(code) + '/join', 'POST');
      openRoom(data.code);
    });
  }
  async function create() {
    await run(async () => {
      await saveEntryIdentity();
      const data = await api<{code:string}>('/rooms','POST',defaults);
      openRoom(data.code);
    });
  }
  async function copyRoom() {
    await run(async () => {
      await navigator.clipboard.writeText(location.origin + '/#room=' + activeCode);
      notice = 'Посилання скопійовано';
    });
  }
</script>

<svelte:window onclick={unlockSound} />

{#snippet howToPlay()}
  <aside class="start-guide" aria-labelledby="guide-title">
    <h2 id="guide-title">Як грати</h2>
    <div class="entry-art"><img src={partyPhone} alt="" width="900" height="676" /></div>
    <div class="guide-step" aria-live="polite">
      <h3>{guide[guideIndex][0]}</h3>
      <p>{guide[guideIndex][1]}</p>
    </div>
    <div class="guide-nav">
      <button class="entry-icon" type="button" aria-label="Попередній крок" onclick={() => guideIndex = (guideIndex + guide.length - 1) % guide.length}>
        <span class="entry-chevron" aria-hidden="true"></span>
      </button>
      <ol aria-label="Кроки гри">
        {#each guide as [title], index}
          <li><button class="guide-dot" type="button" aria-label={title} aria-current={index === guideIndex ? 'step' : undefined}
            onclick={() => guideIndex = index}></button></li>
        {/each}
      </ol>
      <button class="entry-icon" type="button" aria-label="Наступний крок" onclick={() => guideIndex = (guideIndex + 1) % guide.length}>
        <span class="entry-chevron" aria-hidden="true"></span>
      </button>
    </div>
  </aside>
{/snippet}

{#snippet identityFields()}
  <div class="entry-identity">
    <div class="entry-avatar">
      <span class={'avatar avatar-' + entryAvatar} aria-hidden="true">{entryName.trim().slice(0,1).toUpperCase() || '?'}</span>
      <button class="entry-icon" type="button" aria-label="Змінити аватар" title="Змінити аватар"
        onclick={() => entryAvatar = (entryAvatar + 1) % avatars.length}><span class="entry-shuffle" aria-hidden="true"></span></button>
      <span class="visually-hidden" aria-live="polite">{avatars[entryAvatar]}</span>
    </div>
    <div>
      <label for="entry-name">Ігровий нік</label>
      <input id="entry-name" bind:value={entryName} maxlength="32" required autocomplete="nickname"
        disabled={user?.can_rename === false} aria-describedby={user?.can_rename === false ? 'entry-name-locked' : undefined} />
      {#if user?.can_rename === false}<small id="entry-name-locked">Нік можна змінити після гри</small>{/if}
      <label for="entry-avatar-choice">Аватар</label>
      <select id="entry-avatar-choice" bind:value={entryAvatar}>
        {#each avatars as avatar, index}<option value={index}>{avatar}</option>{/each}
      </select>
    </div>
  </div>
{/snippet}

{#snippet brandMark()}
  <span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>
  <span>{brand}</span>
{/snippet}

<header class="top" class:top-entry={entryScreen}>
  <div class="top-inner">
    {#if !entryScreen}<div class="brand">{@render brandMark()}</div>{/if}
    {#if user?.status === 'approved'}
      <nav aria-label="Головна навігація">
        <button class:current={['menu','room'].includes(screen)} onclick={() => navig('menu')}>Грати</button>
        <button class:current={screen === 'history'} onclick={() => navig('history')}>Історія</button>
        <button class:current={screen === 'profile'} onclick={() => navig('profile')}>Профіль</button>
        {#if user.role === 'admin'}<button class:current={screen === 'admin'} onclick={() => navig('admin')}>Адмінпанель</button>{/if}
      </nav>
    {/if}
    <div class="top-tools">
      <button class="sound-toggle" type="button" aria-label="Звукові ефекти" aria-pressed={soundOn} onclick={toggleSound}>
        <span class="sound-icon" class:muted-sound={!soundOn} aria-hidden="true"></span><span>Звук</span>
      </button>
      <label class="theme"><span class="visually-hidden">Тема оформлення</span>
        <select bind:value={theme}><option value="auto">Системна</option><option value="light">Світла</option><option value="dark">Темна</option></select>
      </label>
    </div>
  </div>
</header>

<main class:entry-page={entryScreen} class:room-page={screen === 'room'}>
  {#if error}<p role="alert" class="message error">{error}</p>{/if}
  {#if notice}<p role="status" class="message">{notice}</p>{/if}
  {#if loading}
    <p role="status">Завантажуємо гру…</p>
  {:else if !user}
    <div class="entry-board">
      <div class="entry-masthead">
        <div class="brand entry-brand">{@render brandMark()}</div>
        <p>Зіпсований телефон із ШІ</p>
      </div>
      <div class="start-layout">
        <section class="entry entry-login">
          <div class="entry-avatar" aria-hidden="true"><span class="avatar avatar-0"></span></div>
          <h1>Передай ідею далі</h1>
          <p>Приватна гра для друзів, де фрази стають картинками, а картинки отримують нові описи.</p>
          {#if login && invite}
            <form action="/api/auth/login" method="post">
              <input type="hidden" name="invite" value={invite} />
              <button class="primary entry-primary">Увійти через Telegram</button>
            </form>
          {:else if login}
            <a class="button primary entry-primary" href="/api/auth/login">Увійти через Telegram</a>
          {:else}
            <p class="message">Власник сервера ще має налаштувати вхід через Telegram.</p>
          {/if}
        </section>
        {@render howToPlay()}
      </div>
    </div>
  {:else if user.status !== 'approved'}
    <section class="panel narrow">
      <h1>{user.status === 'pending' ? 'Запит на доступ надіслано' : 'Доступ обмежено'}</h1>
      <p>Доступом до гри керує адміністратор.</p>
      <div class="actions"><button class="primary" onclick={boot}>Перевірити доступ</button>
        <button class="secondary" onclick={() => run(async () => { await api('/auth/logout','POST'); await boot(); })}>Вийти</button></div>
    </section>
  {:else if screen === 'menu'}
    <div class="entry-board">
      <div class="entry-masthead">
        <div class="brand entry-brand">{@render brandMark()}</div>
        <p>Зіпсований телефон із ШІ</p>
      </div>
      <div class="start-layout">
        <section class="entry entry-player">
          {#if !inviteRoom}
            <fieldset class="entry-modes">
              <legend class="visually-hidden">Як увійти в кімнату</legend>
              <label><input class="visually-hidden" type="radio" name="entry-mode" value={false} bind:group={joinByCode} /><span>Нова кімната</span></label>
              <label><input class="visually-hidden" type="radio" name="entry-mode" value={true} bind:group={joinByCode} /><span>Ввести код</span></label>
            </fieldset>
          {/if}
          <h1>{inviteRoom ? 'Вас запросили до гри' : joinByCode ? 'Приєднайся до друзів' : 'Збирайте кімнату'}</h1>
          <form onsubmit={e => {e.preventDefault(); void (inviteRoom || joinByCode ? join() : create());}}>
            {@render identityFields()}
            {#if inviteRoom || joinByCode}
              <div class="entry-code">
                <label for="join">Код кімнати</label>
                <input id="join" bind:value={joinCode} maxlength="7" minlength="7" required autocapitalize="characters" spellcheck="false" />
              </div>
            {/if}
            <div class="actions">
              <button class="primary entry-primary" disabled={busy}>{inviteRoom || joinByCode ? 'Приєднатися' : 'Створити кімнату'}</button>
              {#if inviteRoom}
                <button class="entry-back" type="button" onclick={() => {
                  sessionStorage.removeItem('ai-phone-room-invite');
                  inviteRoom = ''; joinCode = '';
                  window.history.replaceState(null, '', location.pathname);
                }}>Назад до меню</button>
              {/if}
            </div>
          </form>
        </section>
        {@render howToPlay()}
      </div>
    </div>
  {:else if screen === 'profile'}
    <form class="panel narrow" onsubmit={e => {e.preventDefault(); void run(async () => {
      user = await api<ProfileUser>('/me','PATCH',profile);
      entryName = user.nickname;
      entryAvatar = user.avatar;
      notice = 'Профіль збережено';
    });}}>
      <h1>Ігровий профіль</h1>
      <label for="nickname">Ігровий нік</label><input id="nickname" bind:value={profile.nickname} maxlength="32" required
        disabled={!user.can_rename} aria-describedby={!user.can_rename ? 'profile-name-locked' : undefined} />
      {#if !user.can_rename}<p id="profile-name-locked" class="muted">Нік можна змінити після гри</p>{/if}
      <div class="profile-avatar"><span class={'avatar avatar-' + profile.avatar} aria-hidden="true"></span><div>
      <label for="avatar">Аватар</label><select id="avatar" bind:value={profile.avatar}>
        {#each avatars as avatar, i}
          <option value={i}>{avatar}</option>
        {/each}
      </select></div></div>
      <div class="actions"><button class="primary" disabled={busy}>Зберегти</button>
        <button class="secondary" type="button" onclick={() => run(async () => { await api('/auth/logout','POST'); await boot(); })}>Вийти</button></div>
    </form>
  {:else if screen === 'history'}
    <section class="panel">
      <h1>Історія ігор</h1>
      {#if saved}
        {@const game = saved}
        <button class="secondary" onclick={() => saved = undefined}>Усі ігри</button>
        <h2>{modes[game.mode][0]}</h2>
        {#each game.chains as chain, i}
          <details><summary>Ланцюжок {i+1}</summary>
            <Chain {chain} players={game.players} favorites={game.favorites} favorite={id => void run(async () => {
              await api('/favorites/' + id + '?saved=' + !game.favorites.includes(id), 'PUT');
              saved = await api<SavedGame>('/history/' + game.id);
            })} />
          </details>
        {/each}
      {:else if history.length}
        {#each history as item}
          <button class="room-link" onclick={() => run(async () => { saved = await api<SavedGame>('/history/' + item.id); })}>
            <strong>{modes[item.mode][0]}</strong><span>{new Date(item.finished*1000).toLocaleString('uk-UA')}</span>
          </button>
        {/each}
        {#if history.length % 30 === 0}
          <button class="secondary" onclick={() => run(async () => {
            const more = await api<HistoryRow[]>('/history?offset=' + history.length);
            history = [...history, ...more]; if (!more.length) notice = 'Усі ігри завантажено';
          })}>Завантажити ще</button>
        {/if}
      {:else}<p class="muted">Тут з’являться ваші завершені ігри.</p>{/if}
    </section>
  {:else if screen === 'admin'}
    <Admin />
  {:else if screen === 'room'}
    {#if !online}<p role="status" class="message">Підключаємося до кімнати…</p>{/if}
    {#if room}
      {@const current = room}
      {@const isAlbum = ['revealing','finished'].includes(current.phase)}
      {@const albumIndex = current.phase === 'finished' ? selectedChain : current.reveal ?? 0}
      {@const album = current.chains?.[albumIndex] ?? []}
      {@const albumPlayers = current.reveal_players ?? current.players}
      {@const isImageTurn = current.phase === 'generating' || current.phase === 'editing'}
      <div class="room-layout" class:album-layout={isAlbum} class:lobby-layout={current.phase === 'lobby'}
        class:writing-layout={current.phase === 'writing'} class:turn-layout={!isAlbum && current.phase !== 'lobby'}>
        {#if isAlbum}
          <aside class="panel roster album-roster" aria-labelledby="album-roster-title">
            <div class="roster-title"><h2 id="album-roster-title">Альбоми гравців</h2></div>
            <ul>
              {#each albumPlayers as player, i (player.id)}
                <li>
                  {#snippet playerName()}
                    <span class={'avatar avatar-' + player.avatar} aria-hidden="true">{player.nickname.slice(0,1).toUpperCase()}</span>
                    <strong>{player.nickname}</strong>
                  {/snippet}
                  {#if current.phase === 'finished'}
                    <button class="album-player" aria-pressed={i === albumIndex} onclick={() => selectedChain = i}>
                      {@render playerName()}
                    </button>
                  {:else}
                    <div class="album-player" aria-current={i === albumIndex ? 'true' : undefined}>
                      {@render playerName()}
                    </div>
                  {/if}
                </li>
              {/each}
            </ul>
            <button class="secondary exit-album" disabled={!online || busy} onclick={() => act('leave')}>Вийти з кімнати</button>
          </aside>
        {:else if current.phase === 'lobby'}
        <aside class="panel roster">
          <div class="roster-title"><h2>Гравці</h2><span class="muted">{current.players.length} / {current.settings.capacity}</span></div>
          <div class="room-code"><span>Код кімнати</span><span class="code">{current.code}</span></div>
          <ul>{#each current.players as p (p.id)}
            <li><span class={'avatar avatar-' + p.avatar}>{p.nickname.slice(0,1).toUpperCase()}</span>
              <div><strong>{p.nickname}</strong><small>{p.id === current.host ? 'Хост' : p.ready ? 'Готовий' : p.online ? 'У кімнаті' : 'Не в мережі'}</small></div>
              {#if isHost && p.id !== user.id}
                <details class="member-actions"><summary>Дії</summary>
                  <button class="secondary" disabled={!online || busy} onclick={() => act('host',{value:p.id})}>Передати права</button>
                  <button class="secondary" disabled={!online || busy} onclick={() => act('kick',{value:p.id})}>Видалити</button>
                </details>
              {/if}
            </li>
          {/each}</ul>
          <details><summary>Мій нік у кімнаті</summary>
            <form onsubmit={e => {
              e.preventDefault();
              const fields = new FormData(e.currentTarget); void act('rename',{value:fields.get('nickname'),avatar:Number(fields.get('avatar'))});
            }}>
              <label>Нік <input name="nickname" maxlength="32" value={current.players.find(p => p.id === user?.id)?.nickname} required /></label>
              <label>Аватар <select name="avatar" value={current.players.find(p => p.id === user?.id)?.avatar}>
                {#each avatars as avatar, i}<option value={i}>{avatar}</option>{/each}
              </select></label>
              <button class="secondary" disabled={!online || busy}>Зберегти</button>
            </form>
          </details>
          <button class="secondary" disabled={!online || busy} onclick={() => act('leave')}>Вийти з кімнати</button>
        </aside>
        {/if}
        <section class="panel stage">
          <div class="stage-header"><div>
            <div class="stage-meta">{modes[current.settings.mode][0]}{#if current.stage !== undefined && current.total && !['revealing','finished'].includes(current.phase)} <span>Раунд {current.stage+1} із {current.total}</span>{/if}</div>
            {#if current.phase !== 'writing' && current.phase !== 'starting'}
              <h1>{phases[current.phase]}</h1>
            {/if}
          </div>
          {#if current.done !== undefined && !isAlbum}
            <span class="muted done-count">Готові&nbsp;{current.done}/{current.players.length}</span>
          {/if}
          {#if current.deadline && current.phase !== 'starting'}
            <span class="timer" class:timer-low={seconds <= 10} role="timer" aria-label="Час раунду">{Math.floor(seconds/60)}:{String(seconds%60).padStart(2,'0')}</span>
          {/if}</div>
          {#if current.phase === 'starting'}
            <div class="start-countdown">
              <img src={partyPhone} alt="" width="900" height="676" />
              <h1>{phases.starting}</h1>
              {#key seconds}<span class="countdown-number" aria-hidden="true">{Math.max(1, seconds)}</span>{/key}
            </div>
          {:else if current.phase === 'lobby'}
            {#if isHost}
              <h2 id="lobby-presets-title">Режим гри</h2>
              <div class="lobby-presets" role="group" aria-labelledby="lobby-presets-title">
                {#each Object.entries(modes) as [id, preset] (id)}
                  <button class="secondary preset" aria-pressed={id === current.settings.mode} disabled={!online || busy}
                    onclick={() => act('configure',{settings:{...current.settings, mode:id}})}>
                    <span class={'mode-illustration mode-' + id} aria-hidden="true"></span>
                    <span class="preset-copy"><strong>{preset[0]}</strong><small>{preset[1]}</small></span>
                  </button>
                {/each}
              </div>
            {:else}
              <div class="guest-mode">
                <span class={'mode-illustration mode-' + current.settings.mode} aria-hidden="true"></span>
                <p>{modes[current.settings.mode][1]}</p>
              </div>
            {/if}
            {#if !isHost}<p class="lobby-wait" role="status">Хост запустить гру для всіх.</p>{/if}
            <div class="actions round-actions">
              <button class="secondary" onclick={copyRoom}>Запросити друзів</button>
              {#if isHost}
                {@const minimum = current.settings.mode === 'guess' ? 3 : 2}
                {@const needsTopic = ['same', 'battle'].includes(current.settings.mode) && !current.settings.topic}
                <button class="primary" disabled={!online || busy || needsTopic || current.players.length < minimum} onclick={() => act('start')}>Почати гру</button>
                {#if needsTopic}<span class="muted">Збережіть тему в налаштуваннях</span>
                {:else if current.players.length < minimum}<span class="muted">Потрібно гравців: {minimum}</span>{/if}
              {:else}
                <button class="secondary" disabled={!online || busy} onclick={() => act('ready')}>
                  {current.players.find(p => p.id === user?.id)?.ready ? 'Скасувати готовність' : 'Я готовий'}
                </button>
              {/if}
            </div>
            {#if isHost}<details open={(current.settings.mode === 'same' || current.settings.mode === 'battle') && !current.settings.topic}><summary>Налаштування кімнати</summary>
              <form onsubmit={e => {e.preventDefault(); void act('configure',{settings:config});}}>
                <Settings bind:config models={current.models} showMode={false} /><button class="secondary" disabled={!online || busy}>Зберегти налаштування</button>
              </form></details>
            {/if}
          {:else if ['revealing','finished'].includes(current.phase)}
            {#if current.phase === 'revealing'}
              {@const index = current.reveal ?? 0}
              {@const chain = current.chains?.[index] ?? []}
              {@const complete = chain.length >= (current.album_size ?? chain.length)}
              {@const started = chain.length > 0}
              {@const owner = current.reveal_players?.[index]?.nickname}
              <div class="album-playback">
                {#if started}
                  <header class="album-title">
                    <h2>{owner ?? 'Альбом'}</h2>
                    <p class="muted">Альбом {index+1} із {current.chains?.length ?? 0}</p>
                  </header>
                  {#key index}
                    <section class="album-feed" aria-label={'Ходи в альбомі ' + (owner ?? '')}>
                      <Chain {chain} complete={false} playback
                        players={albumPlayers} reactions={current.reactions} votes={current.votes}
                        react={id => void act('react',{value:id})} />
                    </section>
                  {/key}
                {:else}
                  <div class="album-intro album-feed">
                    {#if isHost}
                      <h2>Налаштування альбому</h2>
                      <div class="album-setup">
                        <fieldset>
                          <legend>Режим показу</legend>
                          <div class="album-segments">
                            <label><input class="visually-hidden" type="radio" name="playback" bind:group={albumAuto} value={false} /><span>Вручну</span></label>
                            <label><input class="visually-hidden" type="radio" name="playback" bind:group={albumAuto} value={true} /><span>Автоматично</span></label>
                          </div>
                        </fieldset>
                        <fieldset>
                          <legend>З якого ходу почати</legend>
                          <div class="album-segments">
                            <label><input class="visually-hidden" type="radio" name="order" bind:group={albumReverse} value={false} /><span>З першого</span></label>
                            <label><input class="visually-hidden" type="radio" name="order" bind:group={albumReverse} value={true} /><span>З останнього</span></label>
                          </div>
                        </fieldset>
                      </div>
                    {:else}
                      <h2>Хост готує альбоми</h2>
                      <p>Хост відкриє перший альбом.</p>
                    {/if}
                  </div>
                {/if}
                <div class="album-toolbar playback-controls">
                  <strong role="status">{started
                    ? complete ? 'Кінець альбому' : 'Хід ' + chain.length + ' із ' + current.album_size
                    : 'Показ ще не почався'}</strong>
                  {#if isHost || (complete && chain.some(step => step.image))}
                    <div class="actions">
                      {#if complete && chain.some(step => step.image)}
                        <button class="secondary" onclick={() => void collage(chain).catch(showError)}>Завантажити колаж</button>
                      {/if}
                      {#if isHost}
                      {#if started}
                        <button class="secondary" onclick={() => act('reveal',{value:'-'})}
                          disabled={!online || busy || (index === 0 && chain.length <= 1)}>Назад</button>
                        <button class="secondary" onclick={() => act('reveal',{value:'auto'})}
                          disabled={!online || busy}>{current.auto ? 'Зупинити автопоказ' : 'Автопоказ'}</button>
                      {/if}
                      <button class="primary" onclick={() => act('reveal', started ? {value:'+'} :
                        {value:'begin',album_auto:albumAuto,album_reverse:albumReverse})} disabled={!online || busy}>
                        {!started ? 'Почати показ' : !complete ? 'Відкрити наступний хід' :
                          index + 1 < (current.chains?.length ?? 0) ? 'Наступний альбом' : 'Завершити показ'}
                      </button>
                      {/if}
                    </div>
                  {/if}
                </div>
              </div>
            {:else}
              <div class="album-playback">
                <header class="album-title">
                  <h2>{albumPlayers[albumIndex]?.nickname ?? 'Альбом'}</h2>
                  <p class="muted">Альбом {albumIndex+1} із {current.chains?.length ?? 0}</p>
                </header>
                {#key albumIndex}
                  <section class="album-feed" aria-label="Ходи у вибраному альбомі">
                    <Chain chain={album} players={albumPlayers} votes={current.votes}
                      reactions={current.reactions} complete={false} />
                  </section>
                {/key}
                <div class="album-toolbar playback-controls">
                  {#if album.some(step => step.image)}
                    <button class="secondary" onclick={() => void collage(album).catch(showError)}>Завантажити колаж</button>
                  {/if}
                  {#if isHost}<button class="primary" disabled={!online || busy} onclick={() => act('next')}>До нової гри</button>{/if}
                </div>
              </div>
            {/if}
          {:else}
            {@const locked = current.turn?.done ?? false}
            <div class="turn-board">
            <div class="turn-work" class:locked inert={locked} bind:this={workArea}>
            {#if current.phase === 'voting'}
              {#if current.options?.length}
                <p>Виберіть зображення, за яке хочете проголосувати.</p>
                <div class="results">{#each current.options as item}
                  <div><img src={imageUrl(item.image)} alt="Зображення для голосування" />
                    <button class="secondary" disabled={!online || busy} onclick={() => act('vote',{value:item.image})}>Голосувати</button></div>
                {/each}</div>
              {:else}<p>Немає зображень для голосування.</p>{/if}
            {:else}
            {#if current.phase === 'editing' && current.settings.mode === 'chaos'}<p>Додайте до сцени одну абсурдну деталь.</p>{/if}
            {#if !current.input_image && ['editing','describing','guessing'].includes(current.phase)}
              <p class="message">{current.phase === 'editing' ? 'Зображення ще немає. Створіть сцену за власним промптом.' : 'У попередньому ході зображення не з’явилося.'}</p>
            {/if}
            {#if current.prompt}
              <div class="round-source">
                <span>{(current.stage ?? 0) > 0 ? 'Фраза з попереднього ходу' : 'Спільна тема'}</span>
                <blockquote class="round-prompt">{current.prompt}</blockquote>
              </div>
            {/if}
            {#if isImageTurn}
              {@const variants = current.turn?.variants ?? []}
              {@const chosen = variants.find(item => item.id === current.turn?.selected) ?? variants.at(-1)}
              <div class="creation-workspace">
                <div class="creation-preview">
                  <div class="creation-canvas">
                    {#if chosen}
                      <img src={imageUrl(chosen.id)} alt="Вибране зображення для цього ходу" />
                    {:else if current.input_image}
                      <img src={imageUrl(current.input_image)} alt="Зображення з попереднього ходу" />
                    {:else}
                      <p role="status">{waitingJob ? 'Генеруємо зображення…' : 'Тут з’явиться ваше зображення'}</p>
                    {/if}
                  </div>
                  {#if variants.length > 1}
                    <div class="takes-label">Оберіть варіант для наступного гравця</div>
                    <div class="creation-takes" role="group" aria-label="Варіанти зображення">
                      {#each variants as item, i (item.id)}
                        <button class="variant" aria-label={'Варіант ' + (i+1) + ' · ' + item.model}
                          aria-pressed={chosen?.id === item.id} disabled={!online || busy}
                          onclick={() => act('select',{value:item.id})}>
                          <img src={imageUrl(item.id)} alt="" />
                        </button>
                      {/each}
                    </div>
                  {/if}
                </div>
                <form class="creation-tools" onsubmit={e => {e.preventDefault(); void act('generate',{value:draft,model:modelId,translate});}}>
                  <div class="editor-label"><label for="prompt">Опис для генерації</label><span aria-hidden="true">{draft.length} / {textLimit}</span></div>
                  <span id="prompt-limit" class="visually-hidden">До {textLimit} символів</span>
                  <textarea id="prompt" rows="2" bind:this={editor} bind:value={draft} maxlength={textLimit} aria-describedby="prompt-limit" required
                    placeholder="Опишіть сцену для ШІ своїми словами"></textarea>
                  <div class="generator-controls">
                    {#if available.length}<div>
                      <label for="model">Модель</label><select id="model" bind:value={modelId} required>
                        {#each available as model (model.id)}
                          <option value={model.id}>{model.name}</option>
                        {/each}
                      </select>
                    </div>
                    {:else}<p class="muted no-models" role="status">Зараз немає доступної моделі для цього ходу.</p>{/if}
                    <div class="generate-action">
                      <span role="status" id="attempts-left">{current.attempts_left == null ? 'Спроби в межах квоти' : 'Залишилось спроб: ' + current.attempts_left}</span>
                      <div class="generation-buttons">
                        <button class:primary={!chosen} class:secondary={!!chosen} aria-describedby="attempts-left"
                          disabled={!online || busy || waitingJob || current.attempts_left === 0 || !modelId || !available.length}>
                          {waitingJob ? 'Генеруємо…' : chosen ? 'Ще варіант' : 'Згенерувати'}
                        </button>
                        {#if chosen}
                          <button class="primary" type="button" disabled={!online || busy || waitingJob}
                            onclick={() => act('confirm',{value:chosen.id})}>Далі</button>
                        {/if}
                      </div>
                    </div>
                  </div>
                  {#if current.translation}<label class="check"><input type="checkbox" bind:checked={translate} />Перекласти промпт англійською через DeepL</label>{/if}
                  {#each available.filter(model => model.id === modelId) as model}
                    {#if model.description || (model.stats?.seconds && model.stats.attempts >= 5)}
                      <details class="model-help"><summary>Про вибрану модель</summary>
                        <p class="muted">{model.description}{#if model.stats?.seconds && model.stats.attempts >= 5}
                          Близько {Math.ceil(model.stats.seconds)} с за останніми запитами.
                        {/if}</p>
                      </details>
                    {/if}
                  {/each}
                  {#if current.job?.error}<p role="status" class="message error">{statuses[current.job.error] ?? 'Помилка генерації'}</p>{/if}
                </form>
              </div>
            {:else}
              {#if current.phase === 'writing'}
                <div class="writing-intro">
                  <img src={partyPhone} alt="" width="900" height="676" />
                  <h1>{phases.writing}</h1>
                </div>
              {/if}
              <div class:describe-workspace={!!current.input_image}>
              {#if current.input_image}
                <img class="reference" src={imageUrl(current.input_image)} alt="Зображення з попереднього ходу" />
              {/if}
              <form class:writing-form={current.phase === 'writing'} onsubmit={e => {e.preventDefault(); void act('text',{value:draft});}}>
                <div class="editor-label"><label for="phrase">{current.phase === 'writing' ? 'Початкова фраза' : 'Ваш опис'}</label>
                  <span aria-hidden="true">{draft.length} / {textLimit}</span></div>
                <span id="phrase-limit" class="visually-hidden">До {textLimit} символів</span>
                <textarea id="phrase" rows="2" bind:this={editor} bind:value={draft} maxlength={textLimit} aria-describedby="phrase-limit" required
                  placeholder={current.phase === 'writing' ? 'Наприклад, кіт керує нічним трамваєм' : 'Що тут відбувається?'}></textarea>
                <div class="round-actions"><button class="primary" disabled={!online || busy}>Готово</button></div>
              </form>
              </div>
            {/if}
            {/if}
            </div>
            {#if locked}
              <div class="turn-lock">
                <div class="lock-status">
                  <p role="status"><strong>Хід надіслано</strong><span>{current.done} із {current.players.length} готові</span></p>
                  {#if current.phase !== 'voting'}
                    <button class="secondary" bind:this={changeButton} disabled={!online || busy || seconds === 0} onclick={() => act('resume')}>Змінити</button>
                  {/if}
                </div>
              </div>
            {/if}
            </div>
          {/if}
        </section>
      </div>
    {/if}
  {/if}
</main>
