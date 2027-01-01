import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
	act,
	cleanup,
	fireEvent,
	render,
	screen,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ApiError } from "../lib/api";
import { setConfirmedSession } from "../lib/auth";
import {
	isWorkPending,
	subscribeWork,
	watchMutations,
} from "../lib/updateWork";
import { PlexConnect, type PlexPoll } from "./PlexConnect";

let stopWatching = () => {};

afterEach(() => {
	cleanup();
	stopWatching();
	vi.useRealTimers();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

function setup(pollPin: () => Promise<PlexPoll>) {
	vi.useFakeTimers();
	vi.stubGlobal("open", () => null);
	vi.spyOn(window, "focus").mockImplementation(() => undefined);
	const cache = new QueryClient();
	stopWatching = watchMutations(cache);
	const approved = vi.fn();
	render(
		<QueryClientProvider client={cache}>
			<PlexConnect
				createPin={async () => ({
					pin_id: "opaque",
					auth_url: "https://app.plex.tv/auth#?x",
				})}
				pollPin={pollPin}
				onApproved={approved}
				label="Link Plex"
			/>
		</QueryClientProvider>,
	);
	fireEvent.click(screen.getByRole("button", { name: "Link Plex" }));
	return { approved, cache };
}

async function tick(ms = 0) {
	await act(async () => {
		await vi.advanceTimersByTimeAsync(ms);
	});
}

test("blocks update reloads from creation until approved", async () => {
	const blocked: boolean[] = [];
	const unsubscribe = subscribeWork(() => blocked.push(isWorkPending()));
	const pollPin = vi
		.fn<() => Promise<PlexPoll>>()
		.mockResolvedValueOnce({ status: "pending" })
		.mockResolvedValue({ status: "ok" });
	const { approved } = setup(pollPin);
	await tick();
	await tick(1000);
	expect(pollPin).toHaveBeenCalledOnce();
	expect(isWorkPending()).toBe(true);
	expect(blocked).not.toContain(false);
	await tick(2000);
	expect(approved).toHaveBeenCalledOnce();
	expect(isWorkPending()).toBe(false);
	unsubscribe();
});

test("an expired PIN stops blocking update reloads", async () => {
	setup(() => Promise.reject(new ApiError(404, "expired")));
	await tick(10);
	await tick();
	expect(screen.getByText("Plex sign-in expired — try again.")).toBeTruthy();
	expect(isWorkPending()).toBe(false);
});

test.each(["teardown", "query cancellation", "session change"])(
	"an outstanding poll blocks update reloads past %s",
	async (ending) => {
		let answer!: (poll: PlexPoll) => void;
		const { cache } = setup(
			() =>
				new Promise((resolve) => {
					answer = resolve;
				}),
		);
		await tick();
		if (ending === "query cancellation") await cache.cancelQueries();
		if (ending === "session change") await setConfirmedSession(cache, null);
		cleanup();
		expect(isWorkPending()).toBe(true);
		answer({ status: "pending" });
		await tick();
		expect(isWorkPending()).toBe(false);
	},
);
