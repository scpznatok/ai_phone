<script lang="ts">
  import { modes, type Config, type Model } from './api';
  let { config = $bindable(), models = [], showMode = true }: {config: Config; models?: Model[]; showMode?: boolean} = $props();
</script>

<div class="fields">
  {#if showMode}
  <label for="room-mode">Режим</label>
  <select id="room-mode" bind:value={config.mode}>
    {#each Object.entries(modes) as [id, mode]}
      <option value={id}>{mode[0]}</option>
    {/each}
  </select>
  <p class="muted">{modes[config.mode][1]}</p>
  {/if}
  {#if config.mode === 'battle' || config.mode === 'same'}
    <label for="topic">Спільна тема</label>
    <input id="topic" bind:value={config.topic} maxlength="500" required />
  {/if}
  <div class="settings-grid">
    <label>Місць <input type="number" min="2" max="50" bind:value={config.capacity} required /></label>
    <label>Етапів <input type="number" min="2" max="50" bind:value={config.stages} required /></label>
    <label>Спроб на етап
      <select bind:value={config.attempts}>
        <option value={1}>1</option><option value={3}>3</option><option value={5}>5</option>
        <option value={0}>У межах квоти</option>
      </select>
    </label>
    <label>Текст, с <input type="number" min="15" max="300" bind:value={config.write_seconds} required /></label>
    <label>Зображення, с <input type="number" min="30" max="600" bind:value={config.image_seconds} required /></label>
    <label>Голосування, с <input type="number" min="15" max="180" bind:value={config.vote_seconds} required /></label>
  </div>
  {#if models.length}
    <fieldset>
      <legend>Дозволені моделі</legend>
      <p class="muted">Якщо нічого не вибрати, кімната використовуватиме всі доступні моделі.</p>
      {#each models as model}
        <label class="check"><input type="checkbox" value={model.id} bind:group={config.models} /> {model.name}</label>
      {/each}
    </fieldset>
  {/if}
</div>
