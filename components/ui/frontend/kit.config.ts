import adapter from '@sveltejs/adapter-static';
import type { sveltekit } from '@sveltejs/kit/vite';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** SvelteKit's options, passed to its Vite plugin by both the app build and the tests. */
export const kitConfig: NonNullable<Parameters<typeof sveltekit>[0]> = {
	compilerOptions: {
		// All state_referenced_locally warnings in this project are intentional
		// one-time captures of prop values for editable form fields.
		warningFilter: (warning) => warning.code !== 'state_referenced_locally'
	},
	preprocess: vitePreprocess(),
	// SvelteKit 3 no longer adds $lib by itself.
	alias: { $lib: 'src/lib' },
	adapter: adapter({
		pages: 'build',
		assets: 'build',
		fallback: 'index.html',
		precompress: false,
		strict: false
	})
};
