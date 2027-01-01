// Work an update reload must not interrupt: mutations, plus sign-in and linking
// approvals. Holds no variables, results or credentials.
import type { QueryClient } from "@tanstack/react-query";

let watched: QueryClient | null = null;
const runningMutations = new Set<number>();
const holds = new Set<symbol>();
const listeners = new Set<() => void>();

function notify() {
	for (const listener of listeners) listener();
}

/** Call once, before rendering. */
export function watchMutations(client: QueryClient): () => void {
	watched = client;
	const unsubscribe = client.getMutationCache().subscribe((event) => {
		if (event.type === "updated") {
			// Updates still arrive after the cache is cleared. A mutation paused by
			// then never resumes, so only a running one may keep its ID.
			const { mutationId, state } = event.mutation;
			if (state.status === "pending" && !state.isPaused)
				runningMutations.add(mutationId);
			else runningMutations.delete(mutationId);
		} else if (event.type !== "removed") return;
		notify();
	});
	return () => {
		unsubscribe();
		watched = null;
		runningMutations.clear();
		notify();
	};
}

export function isWorkPending(): boolean {
	return (
		holds.size > 0 ||
		runningMutations.size > 0 ||
		// Includes queued offline mutations still in the cache.
		(watched !== null && watched.isMutating() > 0)
	);
}

export function subscribeWork(listener: () => void): () => void {
	listeners.add(listener);
	return () => {
		listeners.delete(listener);
	};
}

/** Blocks update reloads until the returned function is called. */
export function holdWork(): () => void {
	const hold = Symbol();
	holds.add(hold);
	notify();
	return () => {
		if (holds.delete(hold)) notify();
	};
}

/** Blocks update reloads until `request` settles, even if its caller is gone. */
export function trackWork<T>(request: Promise<T>): Promise<T> {
	return request.finally(holdWork());
}
