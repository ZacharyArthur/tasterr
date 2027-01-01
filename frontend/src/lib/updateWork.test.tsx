import {
	onlineManager,
	QueryClient,
	QueryClientProvider,
} from "@tanstack/react-query";
import { act, cleanup, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { setConfirmedSession } from "./auth";
import { recordDetailOpen, useTasteToggle } from "./taste";
import { isWorkPending, subscribeWork, watchMutations } from "./updateWork";

let client: QueryClient;
let stopWatching: () => void;

beforeEach(() => {
	client = new QueryClient();
	client.mount();
	stopWatching = watchMutations(client);
});

afterEach(() => {
	cleanup();
	stopWatching();
	client.unmount();
	onlineManager.setOnline(true);
	vi.unstubAllGlobals();
});

function write(options: { retry?: number; networkMode?: "always" } = {}) {
	let resolve!: () => void;
	let reject!: (error: Error) => void;
	const mutationFn = vi.fn(
		() =>
			new Promise<void>((done, fail) => {
				resolve = done;
				reject = fail;
			}),
	);
	client
		.getMutationCache()
		.build(client, { mutationFn, retryDelay: 0, ...options })
		.execute(undefined)
		.catch(() => undefined);
	return {
		mutationFn,
		resolve: () => resolve(),
		reject: () => reject(new Error("failed")),
	};
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 10));

test("overlapping writes block through the last settlement after a session reset", async () => {
	const listener = vi.fn();
	const unsubscribe = subscribeWork(listener);
	const first = write();
	const second = write();
	await settle();
	await setConfirmedSession(client, null);
	expect(client.isMutating()).toBe(0);
	expect(isWorkPending()).toBe(true);
	first.resolve();
	await settle();
	expect(isWorkPending()).toBe(true);
	listener.mockClear();
	second.reject();
	await settle();
	expect(isWorkPending()).toBe(false);
	expect(listener).toHaveBeenCalled();
	listener.mockClear();
	unsubscribe();
	write();
	expect(listener).not.toHaveBeenCalled();
});

test("a retained offline queue blocks through reconnection and execution", async () => {
	onlineManager.setOnline(false);
	const queued = write();
	await settle();
	expect(queued.mutationFn).not.toHaveBeenCalled();
	expect(isWorkPending()).toBe(true);
	onlineManager.setOnline(true);
	await settle();
	expect(queued.mutationFn).toHaveBeenCalledOnce();
	client.getMutationCache().clear();
	expect(isWorkPending()).toBe(true);
	queued.resolve();
	await settle();
	expect(isWorkPending()).toBe(false);
});

test("discarding a queued write releases only that write", async () => {
	onlineManager.setOnline(false);
	const running = write({ networkMode: "always" });
	const queued = write();
	await settle();
	client.getMutationCache().clear();
	expect(isWorkPending()).toBe(true);
	running.resolve();
	await settle();
	expect(isWorkPending()).toBe(false);
	onlineManager.setOnline(true);
	await settle();
	expect(queued.mutationFn).not.toHaveBeenCalled();
});

test("a write that pauses after removal stops blocking", async () => {
	const removed = write({ retry: 1 });
	await settle();
	client.getMutationCache().clear();
	onlineManager.setOnline(false);
	expect(isWorkPending()).toBe(true);
	removed.reject();
	await settle();
	expect(removed.mutationFn).toHaveBeenCalledOnce();
	expect(isWorkPending()).toBe(false);
});

test("detail opens are exempt while deliberate taste changes block", async () => {
	let respond!: (response: Response) => void;
	const fetch = vi.fn(
		() =>
			new Promise<Response>((resolve) => {
				respond = resolve;
			}),
	);
	vi.stubGlobal("fetch", fetch);
	recordDetailOpen("movie", 7);
	expect(fetch).toHaveBeenCalledOnce();
	expect(isWorkPending()).toBe(false);

	const { result } = renderHook(
		() => useTasteToggle("movie", 7, "watchlist", false),
		{
			wrapper: ({ children }: { children: ReactNode }) => (
				<QueryClientProvider client={client}>{children}</QueryClientProvider>
			),
		},
	);
	await act(async () => {
		result.current.toggle();
		await settle();
	});
	expect(fetch).toHaveBeenCalledTimes(2);
	expect(isWorkPending()).toBe(true);
	await act(async () => {
		respond(new Response(null, { status: 204 }));
		await settle();
	});
	expect(isWorkPending()).toBe(false);
});
