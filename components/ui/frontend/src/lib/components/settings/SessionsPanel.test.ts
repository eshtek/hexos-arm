import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderComponent, screen, fireEvent, waitFor, within, cleanup } from '$lib/test-utils';
import SessionsPanel from './SessionsPanel.svelte';

const api = vi.hoisted(() => ({
	fetchSessions: vi.fn(),
	fetchSessionOptions: vi.fn(),
	createSession: vi.fn(),
	updateSession: vi.fn(),
	deleteSession: vi.fn()
}));
vi.mock('$lib/api/sessions', () => api);

const OPTIONS = {
	kinds: [
		{ kind: 'movie', label: 'Movie', description: 'Every video disc is ripped as a movie.', disc_types: ['dvd'] },
		{ kind: 'music', label: 'Music', description: "Audio CDs are ripped with this session's format.", disc_types: ['music'] }
	],
	fields: [
		{ key: 'MAINFEATURE', label: 'Main feature only', type: 'bool', kinds: ['movie'] },
		{ key: 'MINLENGTH', label: 'Shortest title to rip (seconds)', type: 'int', kinds: ['movie'], min: 0, max: 99999 },
		{ key: 'AUDIO_FORMAT', label: 'Audio format', type: 'choice', kinds: ['music'], choices: ['flac', 'mp3'] }
	]
};

const FILMS = {
	id: 1, name: 'Films', kind: 'movie', kind_label: 'Movie', description: 'Only the film.',
	overrides: { MAINFEATURE: true, MINLENGTH: 900 }, drive_count: 2
};
const CDS = {
	id: 2, name: 'CDs', kind: 'music', kind_label: 'Music', description: '',
	overrides: {}, drive_count: 0
};

async function renderPanel(props: Record<string, unknown> = {}) {
	renderComponent(SessionsPanel, { props });
	await waitFor(() => expect(api.fetchSessions).toHaveBeenCalled());
	await waitFor(() => expect(screen.queryByText('Loading sessions...')).not.toBeInTheDocument());
}

describe('SessionsPanel', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		api.fetchSessions.mockResolvedValue([FILMS, CDS]);
		api.fetchSessionOptions.mockResolvedValue(OPTIONS);
		api.createSession.mockResolvedValue({ ...FILMS, id: 3 });
		api.updateSession.mockResolvedValue(FILMS);
		api.deleteSession.mockResolvedValue({ success: true, session_id: 1, drives_reset: 2 });
	});
	afterEach(() => cleanup());

	it('lists each session with its kind, drives and settings', async () => {
		const onsessions = vi.fn();
		await renderPanel({ onsessions });

		expect(screen.getByText('Films')).toBeInTheDocument();
		expect(screen.getByText('Only the film.')).toBeInTheDocument();
		expect(screen.getByText('2 drives')).toBeInTheDocument();
		expect(
			screen.getByText('Main feature only: on · Shortest title to rip (seconds): 900')
		).toBeInTheDocument();
		expect(screen.getByText('Uses the global settings.')).toBeInTheDocument();
		expect(onsessions).toHaveBeenCalledWith([FILMS, CDS]);
	});

	it('says so when there are no sessions', async () => {
		api.fetchSessions.mockResolvedValue([]);
		await renderPanel();
		expect(screen.getByText('No sessions yet. Every drive rips automatically.')).toBeInTheDocument();
	});

	it('shows why the list could not be loaded', async () => {
		api.fetchSessions.mockRejectedValue(new Error('ARM is unreachable'));
		await renderPanel();
		expect(screen.getByRole('alert')).toHaveTextContent('ARM is unreachable');
	});

	it('creates a session with only the settings that were filled in', async () => {
		await renderPanel();
		await fireEvent.click(screen.getByText('Add session'));

		await fireEvent.input(screen.getByLabelText('Name'), { target: { value: '  Feature films ' } });
		await fireEvent.change(screen.getByLabelText('Main feature only'), { target: { value: 'true' } });
		expect(screen.getByLabelText('Shortest title to rip (seconds)')).toHaveValue(null);
		await fireEvent.click(screen.getByText('Save session'));

		await waitFor(() => expect(api.createSession).toHaveBeenCalledTimes(1));
		expect(api.createSession).toHaveBeenCalledWith({
			name: 'Feature films', kind: 'movie', description: '', overrides: { MAINFEATURE: true }
		});
		await waitFor(() => expect(screen.queryByText('New session')).not.toBeInTheDocument());
		expect(api.fetchSessions).toHaveBeenCalledTimes(2);
	});

	it("shows only the chosen kind's settings, and sends none from another kind", async () => {
		await renderPanel();
		await fireEvent.click(screen.getByText('Add session'));
		await fireEvent.input(screen.getByLabelText('Name'), { target: { value: 'Discs' } });
		await fireEvent.change(screen.getByLabelText('Main feature only'), { target: { value: 'true' } });

		await fireEvent.change(screen.getByLabelText('Kind'), { target: { value: 'music' } });

		expect(screen.queryByLabelText('Main feature only')).not.toBeInTheDocument();
		await fireEvent.change(screen.getByLabelText('Audio format'), { target: { value: 'mp3' } });
		await fireEvent.click(screen.getByText('Save session'));

		await waitFor(() => expect(api.createSession).toHaveBeenCalledTimes(1));
		expect(api.createSession).toHaveBeenCalledWith({
			name: 'Discs', kind: 'music', description: '', overrides: { AUDIO_FORMAT: 'mp3' }
		});
	});

	it('asks for a name before it calls the API', async () => {
		await renderPanel();
		await fireEvent.click(screen.getByText('Add session'));
		await fireEvent.click(screen.getByText('Save session'));

		expect(screen.getByRole('alert')).toHaveTextContent('Give the session a name.');
		expect(api.createSession).not.toHaveBeenCalled();
	});

	it('edits a session, and a cleared setting goes back to the global one', async () => {
		await renderPanel();
		await fireEvent.click(screen.getByLabelText('Edit Films'));

		expect(screen.getByLabelText('Name')).toHaveValue('Films');
		expect(screen.getByLabelText('Main feature only')).toHaveValue('true');
		expect(screen.getByLabelText('Shortest title to rip (seconds)')).toHaveValue(900);

		await fireEvent.change(screen.getByLabelText('Main feature only'), { target: { value: '' } });
		await fireEvent.input(screen.getByLabelText('Shortest title to rip (seconds)'), { target: { value: '1200' } });
		await fireEvent.click(screen.getByText('Save session'));

		await waitFor(() => expect(api.updateSession).toHaveBeenCalledTimes(1));
		expect(api.updateSession).toHaveBeenCalledWith(1, {
			name: 'Films', kind: 'movie', description: 'Only the film.', overrides: { MINLENGTH: 1200 }
		});
	});

	it("keeps the form open and shows the ripper's reason when a save is refused", async () => {
		api.createSession.mockRejectedValue(new Error("A session named 'Films' already exists"));
		await renderPanel();
		await fireEvent.click(screen.getByText('Add session'));
		await fireEvent.input(screen.getByLabelText('Name'), { target: { value: 'Films' } });
		await fireEvent.click(screen.getByText('Save session'));

		await waitFor(() =>
			expect(screen.getByRole('alert')).toHaveTextContent("A session named 'Films' already exists")
		);
		expect(screen.getByText('New session')).toBeInTheDocument();
		expect(screen.getByLabelText('Name')).toHaveValue('Films');
	});

	it('cancel closes the form without saving', async () => {
		await renderPanel();
		await fireEvent.click(screen.getByLabelText('Edit Films'));
		await fireEvent.click(screen.getByText('Cancel'));

		expect(screen.queryByText('Edit session')).not.toBeInTheDocument();
		expect(api.updateSession).not.toHaveBeenCalled();
	});

	it('deleting says which drives will go back to Automatic, and only deletes once confirmed', async () => {
		const ondrivesreset = vi.fn();
		await renderPanel({ ondrivesreset });
		await fireEvent.click(screen.getByLabelText('Delete Films'));

		const dialog = screen.getByText('Delete session').closest('div')!.parentElement!;
		expect(
			within(dialog).getByText('"Films" will be deleted. 2 drives are set to it and will go back to Automatic.')
		).toBeInTheDocument();
		expect(api.deleteSession).not.toHaveBeenCalled();

		await fireEvent.click(within(dialog).getByText('Delete'));

		await waitFor(() => expect(api.deleteSession).toHaveBeenCalledWith(1));
		await waitFor(() => expect(ondrivesreset).toHaveBeenCalledTimes(1));
		expect(api.fetchSessions).toHaveBeenCalledTimes(2);
	});

	it('a session on no drive is deleted with a plain message and no drive refresh', async () => {
		const ondrivesreset = vi.fn();
		api.deleteSession.mockResolvedValue({ success: true, session_id: 2, drives_reset: 0 });
		await renderPanel({ ondrivesreset });
		await fireEvent.click(screen.getByLabelText('Delete CDs'));

		expect(screen.getByText('"CDs" will be deleted.')).toBeInTheDocument();
		const dialog = screen.getByText('Delete session').closest('div')!.parentElement!;
		await fireEvent.click(within(dialog).getByText('Delete'));

		await waitFor(() => expect(api.deleteSession).toHaveBeenCalledWith(2));
		expect(ondrivesreset).not.toHaveBeenCalled();
	});

	it('cancelling the delete keeps the session', async () => {
		await renderPanel();
		await fireEvent.click(screen.getByLabelText('Delete Films'));
		await fireEvent.click(screen.getByText('Cancel'));

		expect(api.deleteSession).not.toHaveBeenCalled();
		expect(screen.getByText('Films')).toBeInTheDocument();
	});
});
