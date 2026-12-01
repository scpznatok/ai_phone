import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests', timeout: 30000, workers: 1,
  use: { baseURL: 'http://127.0.0.1:5173', ...devices['Desktop Chrome'], launchOptions: {executablePath: process.env.AI_PHONE_BROWSER_PATH} },
  webServer: [
    { command: 'python -m uv run --locked -m tests.serve', cwd: '..', url: 'http://127.0.0.1:8765/health/ready',
      reuseExistingServer: false, timeout: 45000 },
    { command: 'npm run dev', url: 'http://127.0.0.1:5173', env: {AI_PHONE_DEV_TARGET:'http://127.0.0.1:8765'},
      reuseExistingServer: false, timeout: 45000 }
  ],
});
