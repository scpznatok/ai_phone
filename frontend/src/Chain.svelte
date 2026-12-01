<script lang="ts">
  import { collage, imageUrl, type Player, type Step } from './api';
  let { chain, players, reactions = {}, votes = {}, favorites, react, favorite, complete = true, playback = false }:
    {chain:Step[];players:Player[];reactions?:Record<string,number>;votes?:Record<string,number>;
     favorites?:string[]; complete?:boolean; playback?:boolean;react?:(id:string)=>void;favorite?:(id:string)=>void} = $props();
  let error = $state('');

  function follow(node: HTMLElement, scroll: boolean) {
    if (!scroll) return;
    const frame = requestAnimationFrame(() => {
      const feed = node.closest('.album-feed');
      if (feed) feed.scrollTop += Math.max(0, node.getBoundingClientRect().bottom - feed.getBoundingClientRect().bottom + 12);
    });
    return {destroy: () => cancelAnimationFrame(frame)};
  }
</script>

<ol class="chain">
  {#each chain as step, index}
    {@const author = players.find(p => p.id === step.author)}
    <li class:picture={step.image} use:follow={playback && index > 0}>
      <div class="step-head">
        <span class="avatar {'avatar-' + (author?.avatar ?? 0)}" aria-hidden="true">{(author?.nickname ?? 'Г').slice(0,1).toUpperCase()}</span>
        <div><strong>{author?.nickname ?? 'Гравець'}</strong><small>{step.model ?? (index === 0 ? 'Початкова фраза' : 'Опис')}</small></div>
        <span class="step-number" aria-label={'Етап ' + (index+1)}>{index + 1}</span>
      </div>
      <div class="step-content">
      {#if step.image}
        <img src={imageUrl(step.image)} alt="Результат цього етапу" loading={index > 2 ? 'lazy' : 'eager'} />
        {#if step.text}
          <details class="image-prompt">
            <summary>Промпт для генерації</summary>
            <p class="image-caption">{step.text}</p>
          </details>
        {/if}
        <div class="actions">
          <a class="button secondary" href={imageUrl(step.image)} download="ai-phone.webp">Зберегти</a>
          {#if react}<button class="secondary" onclick={() => react?.(step.image!)}>Подобається · {reactions[step.image] ?? 0}</button>{/if}
          {#if favorite}<button class="secondary" onclick={() => favorite?.(step.image!)}>{favorites?.includes(step.image) ? 'Прибрати з улюблених' : 'В улюблені'}</button>{/if}
          {#if step.image in votes}<span>{votes[step.image]} голосів</span>{/if}
        </div>
      {:else if step.text}
        <blockquote class="turn-quote">{step.text}</blockquote>
      {:else}<p class="muted">Хід пропущено</p>{/if}
      {#if step.translated}<details><summary>Англійський переклад промпта</summary><p>{step.translated}</p></details>{/if}
      </div>
    </li>
  {/each}
</ol>
{#if complete && chain.some(s => s.image)}
  <button class="secondary" onclick={() => { error = ''; void collage(chain).catch((e: Error) => error = e.message); }}>Завантажити колаж</button>
  {#if error}<p role="alert">{error}</p>{/if}
{/if}
