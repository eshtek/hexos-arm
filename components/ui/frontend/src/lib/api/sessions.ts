import type {
	SessionSchema as Session,
	SessionOptions,
	SessionDeleteResult
} from '$lib/types/api.gen';
import { apiFetch } from './client';

export type SessionOverrides = Record<string, boolean | number | string>;

export interface SessionInput {
	name: string;
	kind: string;
	description?: string;
	overrides?: SessionOverrides;
}

export function fetchSessions(): Promise<Session[]> {
	return apiFetch<Session[]>('/api/sessions');
}

export function fetchSessionOptions(): Promise<SessionOptions> {
	return apiFetch<SessionOptions>('/api/sessions/options');
}

export function createSession(data: SessionInput): Promise<Session> {
	return apiFetch<Session>('/api/sessions', { method: 'POST', body: JSON.stringify(data) });
}

export function updateSession(sessionId: number, data: Partial<SessionInput>): Promise<Session> {
	return apiFetch<Session>(`/api/sessions/${sessionId}`, {
		method: 'PATCH',
		body: JSON.stringify(data)
	});
}

export function deleteSession(sessionId: number): Promise<SessionDeleteResult> {
	return apiFetch<SessionDeleteResult>(`/api/sessions/${sessionId}`, { method: 'DELETE' });
}
