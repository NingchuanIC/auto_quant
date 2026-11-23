import {defineConfig} from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {proxy: {'/api': process.env.API_PROXY_TARGET || 'http://127.0.0.1:8000'}},
  test: {setupFiles: ['./tests/setup.ts']},
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          controls: ['antd/es/input', 'antd/es/radio', 'antd/es/button'],
        },
      },
    },
  },
});
