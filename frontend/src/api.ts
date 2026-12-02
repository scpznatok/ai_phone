export type Mode = 'classic' | 'classic-image' | 'evolution' | 'chaos' | 'same' | 'guess' | 'battle';
export const modes: Record<Mode, [string, string]> = {
  classic: ['Класика', 'Фраза стає картинкою, а здогадка стає завданням для наступної картинки.'],
  'classic-image': ['Класика з картинки', 'Одразу згенеруйте картинку. Далі чергуйте здогадки й генерацію.'],
  evolution: ['Еволюція', 'Змінюйте одне зображення по черзі.'],
  chaos: ['Хаос', 'На кожному ході додавайте нову абсурдну деталь.'],
  same: ['Спільний промпт', 'Одна фраза на всіх. У кожного своя картинка.'],
  guess: ['Вгадай фразу', 'Відгадайте початкову фразу за зображенням.'],
  battle: ['Битва картинок', 'Створюйте зображення на спільну тему й голосуйте.'],
};
export const phases: Record<string, string> = {
  lobby: 'Кімната', starting: 'Гра починається', writing: 'Напишіть фразу', describing: 'Опишіть зображення',
  guessing: 'Вгадайте фразу', generating: 'Згенеруйте картинку', editing: 'Змініть зображення',
  voting: 'Голосування', revealing: 'Фінальний показ', finished: 'Підсумки гри',
};
export const statuses: Record<string, string> = {
  available: 'Доступна', cold: 'Запуститься за запитом', not_configured: 'Потрібне налаштування',
  disabled: 'Вимкнена', budget_required: 'Потрібен бюджет', rate_limited: 'Ліміт провайдера',
  quota_exhausted: 'Квота вичерпана', provider_error: 'Помилка провайдера', timeout: 'Час очікування вичерпано',
  provider_rejected: 'Провайдер відхилив запит. Спробуйте змінити промпт.',
  invalid_image: 'Провайдер повернув непридатне зображення', expired: 'Раунд уже завершився',
  translation_failed: 'Переклад тимчасово недоступний. Спробуйте без перекладу.',
  restarted: 'Сервер перезапустив генерацію. Повторіть запит.',
};

export type User = { id: string; nickname: string; avatar: number; role: 'player'|'admin'; status: string };
export type ProfileUser = User & { can_rename:boolean };
export type Player = Pick<User, 'id'|'nickname'|'avatar'> & { ready?: boolean; online?: boolean };
export type Config = { mode: Mode; capacity: number; stages: number; attempts: number; topic: string;
  write_seconds: number; image_seconds: number; vote_seconds: number; models: string[] };
export type Model = { id: string; name: string; provider: string; remote: string; encoder?: string;
  description: string; editing: boolean; status: string; estimate: number|null;
  order?: number; preferred?: boolean;
  size: number|null; stats: { attempts: number; successes: number; seconds: number|null; p50:number|null; p95:number|null; inference_seconds:number|null } | null };
export type Step = { author: string; text: string|null; image: string|null; model: string|null; translated?: string|null };
export type Variant = { id: string; model: string; prompt: string };
export type Room = { code:string; version:number; phase:string; host:string; settings:Config;
  players:Player[]; deadline:number|null; now:number; game?:string; stage?:number; total?:number; done?:number;
  prompt?:string; input_image?:string; attempts_left?:number|null;
  turn?:{done:boolean; selected?:string; variants?:Variant[]; text?:string|null};
  translation?:boolean; job?:{id:string;state:string;error?:string}; options?:{image:string;model:string}[];
  chains?:Step[][]; reveal_players?:Player[]; reveal?:number; album_size?:number; auto?:boolean; reactions?:Record<string,number>;
  votes?:Record<string,number>; models:Model[] };
export type HistoryRow = {id:string; mode:Mode; finished:number};
export type SavedGame = HistoryRow & {players:Player[];chains:Step[][];favorites:string[]};

export async function api<T>(path: string, method = 'GET', body?: object, timeout = 12000): Promise<T> {
  const response = await fetch('/api' + path, {
    method, headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(timeout),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new ApiError(response.status, typeof error.detail === 'string' ? error.detail : 'Запит не виконано');
  }
  return response.status === 204 ? undefined as T : await response.json() as T;
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) { super(message); }
}

export const imageUrl = (id: string) => '/api/images/' + encodeURIComponent(id);

export async function collage(chain: Step[]): Promise<void> {
  const images = await Promise.all(chain.filter(s => s.image).map(s => {
    const img = new Image();
    img.src = imageUrl(s.image!);
    return img.decode().then(() => img);
  }));
  if (!images.length) throw new Error('У ланцюжку немає зображень');
  const canvas = document.createElement('canvas');
  const size = 320;
  const columns = Math.min(4, images.length);
  canvas.width = size * columns;
  canvas.height = size * Math.ceil(images.length / columns);
  const context = canvas.getContext('2d');
  if (!context) throw new Error('Колаж недоступний у цьому браузері');
  context.fillStyle = '#151725';
  context.fillRect(0, 0, canvas.width, canvas.height);
  images.forEach((img, i) => {
    const scale = Math.min((size - 12) / img.width, (size - 12) / img.height);
    const width = img.width * scale, height = img.height * scale;
    context.drawImage(img, i % columns * size + (size-width)/2, Math.floor(i/columns)*size + (size-height)/2,
      width, height);
  });
  const blob = await new Promise<Blob|null>(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!blob) throw new Error('Не вдалося зібрати колаж');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'ai-phone-chain.png';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 3000);
}
