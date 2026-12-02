<script lang="ts">
  import { onMount } from 'svelte';
  import { api, statuses, type Model, type User } from './api';

  const limitNames = {
    daily:'Запитів на добу', monthly:'Запитів на місяць', user:'На гравця за добу', room:'На кімнату за добу',
    model:'На модель за добу', provider:'На провайдера за добу', parallel:'Одночасних генерацій',
    rooms:'Активних кімнат', budget:'Місячний бюджет, мікродолари', retention:'Історія, днів',
  };
  type LimitKey = keyof typeof limitNames;
  type Limits = Record<LimitKey,number> & {disabled:string[];providers:string[];estimates:Record<string,number>;
    default:string;display:Record<string,{name:string;description:string;order:number}>};
  type Dashboard = {
    users:User[]; counts:{status:string;total:number}[]; rooms:{phase:string;total:number}[]; online:number;
    models:Model[]; limits:Limits; usage:{state:string;total:number;today:number;estimated_micro_usd:number}[];
    errors:{id:string;provider:string;model:string;error:string;created:number}[];
    audit:{id:number;action:string;target:string;at:number}[]; disk_used:number;
  };
  const accessNames: Record<string,string> = {pending:'Очікує',approved:'Схвалено',rejected:'Відхилено',suspended:'Призупинено'};
  const sections = [
    ['users', 'Користувачі'],
    ['generation', 'Моделі й ліміти'],
    ['compare', 'Тест моделей'],
    ['events', 'Журнал'],
  ] as const;
  const time = (epoch: number) => new Date(epoch * 1000).toLocaleString('uk-UA');
  let data = $state<Dashboard>();
  let limits = $state<Limits>();
  let page = $state(0);
  let section = $state<(typeof sections)[number][0]>('users');
  let error = $state('');
  let message = $state('');
  let invite = $state('');
  let busy = $state(false);
  let prompt = $state('');
  let accepted = $state(false);
  let probes = $state<string[]>([]);
  let results = $state<{name:string;image?:string|null;message?:string;seconds?:number}[]>([]);
  const providers = $derived([...new Set(data?.models.map(model => model.provider) ?? [])]);

  onMount(() => { void run(load); });
  async function load() {
    data = await api<Dashboard>('/admin?offset=' + page * 100);
    limits = structuredClone($state.snapshot(data.limits));
    for (const model of data.models) {
      limits.display[model.id] ??= {name:model.name,description:model.description,order:100};
    }
  }
  async function run(work: () => Promise<void>) {
    if (busy) return;
    busy = true; error = ''; message = '';
    try { await work(); }
    catch (e) { error = e instanceof Error ? e.message : 'Запит не виконано'; }
    finally { busy = false; }
  }
  function change(user: string, status?: string) {
    return run(async () => {
      await api('/admin/users/' + user, 'PATCH', status ? {status} : {revoke:true});
      await load(); message = 'Доступ оновлено';
    });
  }
  function toggle(kind: 'disabled'|'providers', key: string) {
    if (limits) limits[kind] = limits[kind].includes(key) ? limits[kind].filter(id => id !== key) : [...limits[kind],key];
  }
  function testModels() {
    return run(async () => {
      results = [];
      for (const id of probes.slice(0,3)) {
        const name = data?.models.find(m => m.id === id)?.name ?? id;
        try {
          const result = await api<{image:string|null;error:string|null;seconds:number}>('/admin/test','POST',
            {model:id,prompt,confirmed:true},100000);
          results = [...results, {name,image:result.image,seconds:result.seconds,
            message:result.error ? statuses[result.error] ?? result.error : undefined}];
        } catch (e) { results = [...results, {name,message:e instanceof Error ? e.message : 'Помилка'}]; }
      }
      accepted = false;
      await load();
    });
  }
</script>

<section class="admin-dashboard">
  <header class="admin-heading"><h1>Адмінпанель</h1><p class="muted">Керуйте доступом до гри та генерацією зображень</p></header>
  {#if error}<p role="alert" class="message error">{error}</p>{/if}
  {#if message}<p role="status" class="message">{message}</p>{/if}
  {#if data && limits}
    <dl class="dashboard-summary">
      <div><dt>Гравці онлайн</dt><dd><strong>{data.online}</strong><small>Кімнат {data.rooms.reduce((n,x) => n+x.total,0)}</small></dd></div>
      <div><dt>Схвалені користувачі</dt><dd><strong>{data.counts.find(r => r.status === 'approved')?.total ?? 0}</strong><small>Усього {data.counts.reduce((n,x) => n+x.total,0)}</small></dd></div>
      <div><dt>Запити за сьогодні</dt><dd><strong>{data.usage.reduce((n,x) => n+x.today,0)}</strong><small>За місяць {data.usage.reduce((n,x) => n+x.total,0)}</small></dd></div>
      <div><dt>Помилки за місяць</dt><dd><strong>{data.usage.find(v => v.state === 'failed')?.total ?? 0}</strong><small>Успішних {data.usage.find(v => v.state === 'success')?.total ?? 0}</small></dd></div>
      <div><dt>Оцінка витрат за місяць</dt><dd><strong>${(data.usage.reduce((n,x) => n+x.estimated_micro_usd,0)/1e6).toFixed(4)}</strong><small>{(data.disk_used / 1024**3).toFixed(2)} ГБ на диску</small></dd></div>
    </dl>
    <div class="admin-layout">
      <div class="admin-nav" role="group" aria-label="Розділи адмінпанелі">
        {#each sections as [id, label]}
          <button type="button" aria-pressed={section === id} onclick={() => section = id}>{label}</button>
        {/each}
      </div>
      <section class="panel admin-content" aria-labelledby="admin-section-title">
    {#if section === 'users'}
      <div class="section-heading">
        <h2 id="admin-section-title">Користувачі та запрошення</h2>
        <button class="primary" disabled={busy} onclick={() => run(async () => {
          invite = (await api<{link:string}>('/admin/invites','POST')).link;
        })}>Створити запрошення на 24 години</button>
      </div>
      {#if invite}
        <label for="invite-link">Одноразове посилання</label>
        <div class="actions"><input id="invite-link" readonly value={invite} />
          <button class="secondary" onclick={() => run(async () => {
            await navigator.clipboard.writeText(invite); message = 'Посилання скопійовано';
          })}>Копіювати</button></div>
      {/if}
      {#each data.users as account}
        <div class="admin-row">
          <div class="account-name"><span class={'avatar avatar-' + account.avatar} aria-hidden="true"></span><div>
            <strong>{account.nickname}</strong><small>{accessNames[account.status]}{#if account.role === 'admin'} · Адміністратор{/if}</small>
          </div></div>
          {#if account.role !== 'admin'}<div class="actions">
            {#if account.status !== 'approved'}<button class="secondary" disabled={busy} onclick={() => change(account.id,'approved')}>Схвалити</button>{/if}
            {#if account.status === 'pending'}<button class="secondary" disabled={busy} onclick={() => change(account.id,'rejected')}>Відхилити</button>{/if}
            {#if account.status === 'approved'}<button class="secondary" disabled={busy} onclick={() => change(account.id,'suspended')}>Призупинити</button>{/if}
            <button class="secondary" disabled={busy} onclick={() => change(account.id)}>Відкликати сесії</button>
          </div>{/if}
        </div>
      {:else}<p class="muted">На цій сторінці немає користувачів.</p>{/each}
      <div class="actions">
        {#if page}<button class="secondary" disabled={busy} onclick={() => run(async () => { page--; await load(); })}>Попередня сторінка</button>{/if}
        {#if data.users.length === 100}<button class="secondary" disabled={busy} onclick={() => run(async () => { page++; await load(); })}>Наступна сторінка</button>{/if}
      </div>
    {:else if section === 'generation'}
      <h2 id="admin-section-title">Моделі й ліміти</h2>
      <form onsubmit={e => {
        e.preventDefault(); void run(async () => { await api('/admin/limits','PUT',limits); await load(); message = 'Налаштування збережено'; });
      }} oninvalidcapture={e => {
        if (e.target instanceof HTMLElement) {
          const details = e.target.closest('details');
          if (details) details.open = true;
        }
      }}>
        <h3>Квоти й бюджет</h3>
        <div class="settings-grid">{#each Object.entries(limitNames) as [key,name]}
          <label>{name}<input type="number" min={['parallel','rooms','retention'].includes(key) ? 1 : 0} bind:value={limits[key as LimitKey]} required /></label>
        {/each}</div>
        <fieldset class="provider-list"><legend>Провайдери</legend>
          {#each providers as provider}<label class="check"><input type="checkbox" checked={!limits.providers.includes(provider)}
            onchange={() => toggle('providers',provider)} />{provider}</label>{/each}
        </fieldset>
        <label for="default-model">Модель за замовчуванням</label>
        <select id="default-model" bind:value={limits.default}>
          {#each data.models as model}<option value={model.id}>{model.name}</option>{/each}
        </select>
        <h3>Каталог моделей</h3>
        <div class="model-list">
        {#each data.models as model (model.id)}
          <details class="model-row">
            <summary><span class="model-name">{model.name}<small>{model.provider}</small></span>
              <span class="model-status" class:available={['available','cold'].includes(model.status)}>{statuses[model.status] ?? model.status}</span></summary>
            <p class="muted">{model.provider} · {model.remote}</p>
            {#if model.encoder}<p class="muted">{model.encoder}</p>{/if}
            {#if model.stats}<p>{model.stats.successes} успішних з {model.stats.attempts}
              {#if model.stats.seconds} · {model.stats.seconds.toFixed(1)} с у середньому{/if}</p>
            {#if model.stats.attempts >= 5 && model.stats.p50 !== null && model.stats.p95 !== null}<p>p50 {model.stats.p50.toFixed(1)} с · p95 {model.stats.p95.toFixed(1)} с</p>{/if}
            {#if model.stats.inference_seconds !== null}<p>Виміряно {model.stats.inference_seconds.toFixed(1)} с усередині inference (до 250 останніх запитів).</p>{/if}
            {/if}
            <label class="check"><input type="checkbox" checked={!limits.disabled.includes(model.id)}
              onchange={() => toggle('disabled',model.id)} />Увімкнена</label>
            <div class="settings-grid">
              <label>Назва<input bind:value={limits.display[model.id].name} maxlength="60" required /></label>
              <label>Опис<input bind:value={limits.display[model.id].description} maxlength="250" required /></label>
              <label>Порядок<input type="number" min="0" max="999" bind:value={limits.display[model.id].order} required /></label>
              <label>Резерв за запит, мікродолари<input type="number" min="0" max="10000000"
                value={limits.estimates[model.id] ?? model.estimate ?? ''} oninput={e => {
                if (!limits) return;
                if (!e.currentTarget.value) delete limits.estimates[model.id];
                else limits.estimates[model.id] = e.currentTarget.valueAsNumber;
              }} /></label>
            </div>
          </details>
        {/each}
        </div>
        <div class="admin-save"><button class="primary" disabled={busy}>Зберегти каталог і ліміти</button></div>
      </form>
    {:else if section === 'compare'}
      <h2 id="admin-section-title">Порівняти моделі</h2>
      <form onsubmit={e => {e.preventDefault(); void testModels();}}>
        <label for="probe">Спільний промпт</label><textarea id="probe" bind:value={prompt} required maxlength="1000"></textarea>
        <fieldset><legend>Від однієї до трьох моделей</legend>
          {#each data.models.filter(m => ['available','cold'].includes(m.status)) as model}
            <label class="check"><input type="checkbox" value={model.id} bind:group={probes} />{model.name}</label>
          {/each}
        </fieldset>
        <label class="check"><input type="checkbox" bind:checked={accepted} required />Підтверджую реальні запити в межах квоти й бюджету</label>
        <button class="primary" disabled={busy || !accepted || !probes.length || probes.length > 3}>{busy ? 'Виконуємо запити…' : 'Запустити перевірку'}</button>
      </form>
      <div class="results">{#each results as result}
        <div><strong>{result.name}</strong>
          {#if result.seconds !== undefined}<p>{result.seconds.toFixed(1)} с</p>{/if}
          {#if result.image}<img src={'data:image/webp;base64,' + result.image} alt={'Результат ' + result.name} />{/if}
          {#if result.message}<p>{result.message}</p>{/if}
        </div>
      {/each}</div>
    {:else}
    <h2 id="admin-section-title">Журнал</h2>
    <details open><summary>Останні помилки</summary>
      {#each data.errors as event}<p>{time(event.created)} · {event.model} · {statuses[event.error] ?? event.error}</p>
      {:else}<p>Помилок генерацій ще немає.</p>{/each}
    </details>
    <details><summary>Журнал адміністративних дій</summary>
      {#each data.audit as event}<p>{time(event.at)} · {event.action} · {event.target}</p>
      {:else}<p>Записів ще немає.</p>{/each}
    </details>
    {/if}
      </section>
    </div>
  {:else if busy}<p role="status">Завантажуємо статистику…</p>
  {:else}<button class="secondary" onclick={() => run(load)}>Спробувати знову</button>{/if}
</section>

<style>
  .admin-heading h1 {font-size:2.4rem;margin-bottom:6px;}
  .dashboard-summary {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));margin:24px 0;gap:1px;background:var(--line);border:1px solid var(--line);border-radius:14px;overflow:hidden;}
  .dashboard-summary > div {padding:14px;background:var(--surface);}
  dt {color:var(--muted);font-size:.85rem;}
  dd {margin:2px 0;font-variant-numeric:tabular-nums;}
  dd strong {font:750 1.55rem/1.2 var(--display);}
  .admin-layout {display:grid;grid-template-columns:185px minmax(0,1fr);gap:20px;align-items:start;}
  .admin-nav {display:grid;gap:4px;padding:6px;border-radius:12px;background:var(--hero);}
  .admin-nav button {justify-content:start;background:transparent;font-weight:800;}
  .admin-nav button:hover {background:var(--surface);}
  .admin-nav button[aria-pressed=true] {background:var(--top);color:var(--top-ink);}
  .admin-content h2 {font-size:1.55rem;}
  .section-heading {display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px;}
  .section-heading h2 {margin:0;}
  .admin-row {border-top:1px solid var(--line);padding:14px 0;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;}
  .admin-row .actions {margin:0;}
  .account-name {display:flex;align-items:center;gap:10px;min-width:0;overflow-wrap:anywhere;}
  small {display:block;}
  #invite-link {flex:1 1 180px;min-width:0;}
  h3 {margin:22px 0 8px;font:750 1.08rem var(--display);}
  .provider-list {display:flex;flex-wrap:wrap;gap:0 18px;margin:14px 0;}
  .model-list {margin-top:8px;border:1px solid var(--line);border-radius:12px;padding:0 12px;}
  .model-row {margin:0;padding:7px 0;}
  .model-row:first-child {border-top:0;}
  .model-row summary {display:grid;grid-template-columns:9px minmax(0,1fr) minmax(0,auto);align-items:center;gap:8px;min-height:50px;padding:6px 0;}
  .model-row summary::-webkit-details-marker {display:none;}
  .model-row summary::before {content:"";width:6px;height:6px;border-right:2px solid;border-top:2px solid;rotate:45deg;}
  .model-row[open] summary::before {rotate:135deg;}
  .model-name {overflow-wrap:anywhere;}
  .model-name small {font-size:.74rem;}
  .model-status {max-width:16ch;border-radius:7px;padding:4px 8px;font-size:.77rem;background:var(--bg);color:var(--muted);text-align:center;}
  .model-status.available {background:var(--mint);color:#123a32;}
  .admin-save {display:flex;justify-content:end;margin-top:18px;}
  @media (max-width:760px) {
    .admin-layout {grid-template-columns:minmax(0,1fr);gap:10px;}
    .admin-nav {grid-template-columns:repeat(2,minmax(0,1fr));}
    .admin-nav button {justify-content:center;padding-inline:7px;}
    .dashboard-summary {grid-template-columns:repeat(2,minmax(0,1fr));}
    .dashboard-summary > div:last-child {grid-column:1/-1;}
    .admin-save button {width:100%;}
    .admin-heading h1 {font-size:2rem;}
  }
</style>
