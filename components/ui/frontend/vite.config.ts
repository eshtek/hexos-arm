import { sveltekit } from '@sveltejs/kit/vite';
import { kitConfig } from './kit.config.ts';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
	plugins: [tailwindcss(), sveltekit(kitConfig)],
	server: {
		proxy: {
			'/api': {
				target: 'http://localhost:8888',
				changeOrigin: true
			}
		}
	}
});
