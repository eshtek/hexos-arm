<script lang="ts">
	import { onMount } from 'svelte';
	import type {
		SessionSchema as Session,
		SessionOptions,
		SessionField
	} from '$lib/types/api.gen';
	import {
		fetchSessions,
		fetchSessionOptions,
		createSession,
		updateSession,
		deleteSession,
		type SessionOverrides
	} from '$lib/api/sessions';
	import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';

	interface Props {
		/** Called with the current list after every load, so the page can offer it on each drive. */
		onsessions?: (sessions: Session[]) => void;
		/** Called after a session is deleted: drives that were set to it are automatic again. */
		ondrivesreset?: () => void;
	}

	let { onsessions, ondrivesreset }: Props = $props();

	/**
	 * One form value per setting. Empty means "use the global setting".
	 * A number input binds a number, or null once it is cleared, so a value
	 * is not always text.
	 */
	type DraftValue = string | number | null | undefined;
	type Draft = {
		id: number | null;
		name: string;
		kind: string;
		description: string;
		values: Record<string, DraftValue>;
	};

	let sessions = $state<Session[]>([]);
	let options = $state<SessionOptions | null>(null);
	let loading = $state(true);
	let loadError = $state('');
	let draft = $state<Draft | null>(null);
	let saving = $state(false);
	let formError = $state('');
	let pendingDelete = $state<Session | null>(null);
	let deleting = $state(false);

	const inputClass =
		'w-full rounded-md border border-primary/25 bg-primary/5 px-3 py-2 text-sm focus:border-primary focus:outline-hidden focus:ring-1 focus:ring-primary dark:border-primary/30 dark:bg-primary/10 dark:text-white';

	let draftFields = $derived(
		draft && options ? options.fields.filter((f) => f.kinds.includes(draft!.kind)) : []
	);
	let draftKind = $derived(draft && options ? options.kinds.find((k) => k.kind === draft!.kind) : undefined);

	async function load() {
		try {
			const [list, opts] = await Promise.all([
				fetchSessions(),
				options ? Promise.resolve(options) : fetchSessionOptions()
			]);
			sessions = list;
			options = opts;
			loadError = '';
			onsessions?.(list);
		} catch (e) {
			loadError = e instanceof Error ? e.message : 'Could not load sessions';
		} finally {
			loading = false;
		}
	}

	onMount(load);

	function fieldFor(key: string): SessionField | undefined {
		return options?.fields.find((f) => f.key === key);
	}

	function showValue(field: SessionField | undefined, value: unknown): string {
		if (field?.type === 'bool') return value ? 'on' : 'off';
		return String(value);
	}

	/** "Main feature only: on · Shortest title to rip (seconds): 900" */
	function summary(session: Session): string {
		const entries = Object.entries(session.overrides ?? {});
		if (entries.length === 0) return 'Uses the global settings.';
		return entries
			.map(([key, value]) => {
				const field = fieldFor(key);
				return `${field?.label ?? key}: ${showValue(field, value)}`;
			})
			.join(' · ');
	}

	function startNew() {
		formError = '';
		draft = {
			id: null,
			name: '',
			kind: options?.kinds[0]?.kind ?? 'movie',
			description: '',
			values: {}
		};
	}

	function startEdit(session: Session) {
		formError = '';
		const values: Record<string, DraftValue> = {};
		for (const [key, value] of Object.entries(session.overrides ?? {})) {
			values[key] = String(value);
		}
		draft = {
			id: session.id,
			name: session.name,
			kind: session.kind,
			description: session.description ?? '',
			values
		};
	}

	function cancelEdit() {
		draft = null;
		formError = '';
	}

	/** Only the settings the chosen kind has, and only the ones that were filled in. */
	function overridesFromDraft(d: Draft): SessionOverrides {
		const overrides: SessionOverrides = {};
		for (const field of options?.fields ?? []) {
			if (!field.kinds.includes(d.kind)) continue;
			const raw = String(d.values[field.key] ?? '').trim();
			if (raw === '') continue;
			if (field.type === 'bool') overrides[field.key] = raw === 'true';
			else if (field.type === 'int') overrides[field.key] = Number(raw);
			else overrides[field.key] = raw;
		}
		return overrides;
	}

	async function save() {
		if (!draft) return;
		const name = draft.name.trim();
		if (!name) {
			formError = 'Give the session a name.';
			return;
		}
		saving = true;
		formError = '';
		const body = {
			name,
			kind: draft.kind,
			description: draft.description.trim(),
			overrides: overridesFromDraft(draft)
		};
		try {
			if (draft.id === null) await createSession(body);
			else await updateSession(draft.id, body);
			draft = null;
			await load();
		} catch (e) {
			formError = e instanceof Error ? e.message : 'Could not save the session';
		} finally {
			saving = false;
		}
	}

	async function confirmDelete() {
		if (!pendingDelete) return;
		const session = pendingDelete;
		deleting = true;
		try {
			const result = await deleteSession(session.id);
			pendingDelete = null;
			if (draft?.id === session.id) draft = null;
			await load();
			if (result.drives_reset) ondrivesreset?.();
		} catch (e) {
			loadError = e instanceof Error ? e.message : 'Could not delete the session';
			pendingDelete = null;
		} finally {
			deleting = false;
		}
	}

	function deleteMessage(session: Session): string {
		const count = session.drive_count ?? 0;
		if (count === 0) return `"${session.name}" will be deleted.`;
		const drives = count === 1 ? '1 drive is' : `${count} drives are`;
		return `"${session.name}" will be deleted. ${drives} set to it and will go back to Automatic.`;
	}
</script>

<div data-sessions-panel class="space-y-3">
	<div class="flex flex-wrap items-start gap-3">
		<div class="min-w-0 flex-1">
			<h3 class="text-sm font-semibold text-gray-900 dark:text-white">Sessions</h3>
			<p class="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
				A session is a ripping profile. Set a drive to a session and every disc that fits the session is
				ripped that way. Any other disc in that drive is ripped automatically.
			</p>
		</div>
		<button
			type="button"
			onclick={startNew}
			disabled={loading || !options || draft !== null}
			class="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary hover:bg-primary-hover disabled:opacity-50"
		>Add session</button>
	</div>

	{#if loadError}
		<div role="alert" class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-400">
			{loadError}
		</div>
	{/if}

	{#if loading}
		<p class="py-4 text-center text-sm text-gray-400">Loading sessions...</p>
	{:else if sessions.length === 0 && !loadError && draft === null}
		<p class="py-4 text-center text-sm text-gray-400">No sessions yet. Every drive rips automatically.</p>
	{:else}
		<ul class="divide-y divide-primary/10 rounded-lg border border-primary/15 dark:divide-primary/15 dark:border-primary/20">
			{#each sessions as session (session.id)}
				<li data-session-row class="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2.5">
					<div class="min-w-0 flex-1">
						<div class="flex flex-wrap items-center gap-2">
							<span class="text-sm font-medium text-gray-900 dark:text-white">{session.name}</span>
							<span class="rounded-sm bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-primary-text dark:text-primary-text-dark">
								{session.kind_label ?? session.kind}
							</span>
							{#if (session.drive_count ?? 0) > 0}
								<span class="text-[11px] text-gray-500 dark:text-gray-400">
									{session.drive_count === 1 ? '1 drive' : `${session.drive_count} drives`}
								</span>
							{/if}
						</div>
						{#if session.description}
							<p class="mt-0.5 text-xs text-gray-600 dark:text-gray-300">{session.description}</p>
						{/if}
						<p class="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">{summary(session)}</p>
					</div>
					<button
						type="button"
						onclick={() => startEdit(session)}
						disabled={draft !== null}
						aria-label={`Edit ${session.name}`}
						class="rounded-md border border-primary/20 px-2.5 py-1 text-xs font-medium text-primary-text transition-colors hover:bg-primary/10 disabled:opacity-50 dark:text-primary-text-dark"
					>Edit</button>
					<button
						type="button"
						onclick={() => { pendingDelete = session; }}
						disabled={deleting}
						aria-label={`Delete ${session.name}`}
						class="rounded-md border border-red-300 px-2.5 py-1 text-xs font-medium text-red-700 transition-colors hover:bg-red-50 disabled:opacity-50 dark:border-red-800 dark:text-red-400 dark:hover:bg-red-900/20"
					>Delete</button>
				</li>
			{/each}
		</ul>
	{/if}

	{#if draft}
		<form
			data-session-form
			class="space-y-3 rounded-lg border border-primary/20 bg-primary/5 p-4 dark:border-primary/25"
			onsubmit={(e) => { e.preventDefault(); save(); }}
		>
			<h4 class="text-sm font-semibold text-gray-900 dark:text-white">
				{draft.id === null ? 'New session' : 'Edit session'}
			</h4>

			<div class="grid gap-3 md:grid-cols-2">
				<label class="block text-xs font-medium text-gray-700 dark:text-gray-300">
					Name
					<input type="text" maxlength="100" bind:value={draft.name} class="mt-1 {inputClass}" />
				</label>
				<label class="block text-xs font-medium text-gray-700 dark:text-gray-300">
					Kind
					<select bind:value={draft.kind} class="mt-1 {inputClass}">
						{#each options?.kinds ?? [] as kind (kind.kind)}
							<option value={kind.kind}>{kind.label}</option>
						{/each}
					</select>
				</label>
			</div>
			{#if draftKind}
				<p class="text-xs text-gray-500 dark:text-gray-400">{draftKind.description}</p>
			{/if}

			<label class="block text-xs font-medium text-gray-700 dark:text-gray-300">
				Description
				<input type="text" maxlength="255" bind:value={draft.description} class="mt-1 {inputClass}" />
			</label>

			{#if draftFields.length > 0}
				<div class="grid gap-3 md:grid-cols-2">
					{#each draftFields as field (field.key)}
						<label class="block text-xs font-medium text-gray-700 dark:text-gray-300">
							{field.label}
							{#if field.type === 'bool'}
								<select bind:value={draft.values[field.key]} class="mt-1 {inputClass}">
									<option value="">Global setting</option>
									<option value="true">On</option>
									<option value="false">Off</option>
								</select>
							{:else if field.type === 'choice'}
								<select bind:value={draft.values[field.key]} class="mt-1 {inputClass}">
									<option value="">Global setting</option>
									{#each field.choices ?? [] as choice (choice)}
										<option value={choice}>{choice}</option>
									{/each}
								</select>
							{:else}
								<input
									type="number"
									min={field.min ?? undefined}
									max={field.max ?? undefined}
									step="1"
									placeholder="Global setting"
									bind:value={draft.values[field.key]}
									class="mt-1 {inputClass}"
								/>
							{/if}
						</label>
					{/each}
				</div>
			{/if}

			{#if formError}
				<p role="alert" class="text-sm text-red-600 dark:text-red-400">{formError}</p>
			{/if}

			<div class="flex justify-end gap-2">
				<button
					type="button"
					onclick={cancelEdit}
					disabled={saving}
					class="rounded-lg border border-primary/20 px-3 py-1.5 text-xs font-medium text-primary-text hover:bg-primary/10 disabled:opacity-50 dark:text-primary-text-dark"
				>Cancel</button>
				<button
					type="submit"
					disabled={saving}
					class="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-on-primary hover:bg-primary-hover disabled:opacity-50"
				>{saving ? 'Saving...' : 'Save session'}</button>
			</div>
		</form>
	{/if}
</div>

<ConfirmDialog
	open={pendingDelete !== null}
	title="Delete session"
	message={pendingDelete ? deleteMessage(pendingDelete) : ''}
	confirmLabel="Delete"
	variant="danger"
	onconfirm={confirmDelete}
	oncancel={() => { pendingDelete = null; }}
/>
