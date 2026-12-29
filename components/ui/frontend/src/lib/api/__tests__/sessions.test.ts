import { describe, it, expect, vi, beforeEach } from 'vitest';
import {
	fetchSessions,
	fetchSessionOptions,
	createSession,
	updateSession,
	deleteSession
} from '$lib/api/sessions';

const mockFetch = vi.fn();
vi.stubGlobal('fetch', mockFetch);

function answer(body: unknown, ok = true, status = 200) {
	mockFetch.mockResolvedValue({ ok, status, statusText: 'x', json: () => Promise.resolve(body) });
}

describe('sessions api', () => {
	beforeEach(() => vi.clearAllMocks());

	it('lists sessions and their options', async () => {
		answer([{ id: 1, name: 'Movie', kind: 'movie' }]);
		expect(await fetchSessions()).toEqual([{ id: 1, name: 'Movie', kind: 'movie' }]);
		expect(mockFetch.mock.calls[0][0]).toBe('/api/sessions');

		answer({ kinds: [], fields: [] });
		await fetchSessionOptions();
		expect(mockFetch.mock.calls[1][0]).toBe('/api/sessions/options');
	});

	it('creates, updates and deletes', async () => {
		answer({ id: 9, name: 'Films', kind: 'movie' });
		await createSession({ name: 'Films', kind: 'movie', overrides: { MAINFEATURE: true } });
		let [url, init] = mockFetch.mock.calls[0];
		expect(url).toBe('/api/sessions');
		expect(init.method).toBe('POST');
		expect(JSON.parse(init.body)).toEqual({ name: 'Films', kind: 'movie', overrides: { MAINFEATURE: true } });

		await updateSession(9, { description: 'new' });
		[url, init] = mockFetch.mock.calls[1];
		expect(url).toBe('/api/sessions/9');
		expect(init.method).toBe('PATCH');
		expect(JSON.parse(init.body)).toEqual({ description: 'new' });

		answer({ success: true, session_id: 9, drives_reset: 2 });
		expect((await deleteSession(9)).drives_reset).toBe(2);
		[url, init] = mockFetch.mock.calls[2];
		expect(url).toBe('/api/sessions/9');
		expect(init.method).toBe('DELETE');
	});

	it("throws the ripper's reason when a session is refused", async () => {
		answer({ detail: "A session named 'Films' already exists" }, false, 409);
		await expect(createSession({ name: 'Films', kind: 'movie' })).rejects.toThrow(
			"A session named 'Films' already exists"
		);
	});
});
