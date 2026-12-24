import {
	onlineManager,
	QueryClient,
	QueryClientProvider,
} from "@tanstack/react-query";
import {
	act,
	cleanup,
	createEvent,
	fireEvent,
	render,
	screen,
	waitFor,
	within,
} from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "../App";
import type { AnimeCard, AnimeInventory, AnimeTarget } from "../lib/api";
import { ME_QUERY_KEY, setConfirmedSession } from "../lib/auth";
import { animeAvailabilityKey } from "../lib/availability";

const user = {
	id: 1,
	display_name: "Viewer",
	avatar_url: null,
	is_admin: false,
};
const inventory = "/api/v1/anime/seasons";
const fall = `${inventory}/2026/fall`;
const match = `${fall}/1/match`;
const me = "/api/v1/auth/me";
const availability = "/api/v1/availability";
const request = "/api/v1/request";
const seasons: AnimeInventory["seasons"] = [
	{ year: 2025, season: "spring" },
	{ year: 2026, season: "summer" },
	{ year: 2026, season: "fall" },
	{ year: 2027, season: "winter" },
	{ year: 2027, season: "summer" },
	{ year: 2028, season: "summer" },
];
const seasonUrl = "/anime?year=2026&season=fall";
const target: AnimeTarget = { media_type: "tv", id: 8 };
const card: AnimeCard = {
	mal_id: 1,
	title: "Lantern 2nd Season: Part 2",
	search_text: "Lantern",
	format: "TV",
	members: 1234567,
	mal_score: 8.25,
	continuing: true,
	poster_url: null,
	target: null,
	resolution: "lookup",
};
const direct: AnimeCard = { ...card, resolution: "direct", target };
const detail = {
	...target,
	title: "Lantern",
	cast: [],
	seasons: [],
	watch: { flatrate: [] },
	genres: [],
	recommendations: [
		{ id: 2, media_type: "movie", title: "Related", year: 2026 },
	],
	similar: [],
};
function json(body: unknown, status = 200) {
	return Response.json(body, { status });
}
function deferred() {
	let resolve!: (result: Response) => void;
	const promise = new Promise<Response>((done) => {
		resolve = done;
	});
	return { resolve, promise };
}

function mount(
	entries: AnimeCard[] = [card],
	reply?: (
		url: string,
		init?: RequestInit,
	) => Response | Promise<Response> | undefined,
	path = "/anime",
) {
	const client = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	client.setQueryData(ME_QUERY_KEY, user);
	client.setQueryData(["config"], {
		appearance: { theme: "light", accent: "violet" },
		seerr_configured: true,
	});
	const calls: string[] = [];
	vi.stubGlobal(
		"fetch",
		vi.fn(async (url: string, init?: RequestInit) => {
			calls.push(url);
			const response = reply?.(url, init);
			if (response) return response;
			if (url === inventory) return json({ current: seasons[2], seasons });
			if (url === me) return json(user);
			if (url === "/api/v1/auth/methods") return json({ plex: true });
			if (url === match) return json({ target: null });
			if (url.startsWith(`${inventory}/`)) return json({ entries });
			if (url.startsWith("/api/v1/search?")) return json({ results: [] });
			if (url === "/api/v1/title/tv/8") return json(detail);
			if (url === "/api/v1/signals" || url.endsWith("/destinations"))
				return json({ available: false, destinations: [] });
			return json({}, 404);
		}),
	);
	const router = createMemoryRouter([{ path: "*", element: <App /> }], {
		initialEntries: [path],
	});
	render(
		<QueryClientProvider client={client}>
			<RouterProvider router={router} />
		</QueryClientProvider>,
	);
	return {
		client,
		calls,
		router,
		url: () => router.state.location.pathname + router.state.location.search,
		searches: () => calls.filter((url) => url.startsWith("/api/v1/search?")),
	};
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const lantern = () =>
	screen.findByRole("button", { name: /Lantern 2nd Season: Part 2/ });
async function advance(ms: number) {
	await act(async () => {
		await vi.advanceTimersByTimeAsync(ms);
	});
}

afterEach(() => {
	cleanup();
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

test("Anime beside Search opens the themed grid with full, referrer-free cards", async () => {
	vi.stubGlobal("innerWidth", 375);
	const app = mount(
		[
			{
				...card,
				poster_url: "https://cdn.myanimelist.net/images/anime/1/23.jpg",
			},
			{
				...card,
				mal_id: 2,
				title: "First special",
				format: "TV Special",
				members: 0,
				mal_score: 0,
				continuing: false,
			},
			{
				...card,
				mal_id: 3,
				title: "Next special",
				format: "Special",
				members: null,
				mal_score: null,
				continuing: false,
			},
		],
		undefined,
		"/search",
	);
	const link = screen.getByRole("link", { name: "Anime" });
	expect(screen.getByRole("link", { name: "Search" }).nextElementSibling).toBe(
		link,
	);
	expect(link.getAttribute("href")).toBe("/anime");
	fireEvent.click(link);
	const first = await lantern();
	expect(app.url()).toBe(seasonUrl);
	expect(first.closest("[data-theme]")?.getAttribute("data-theme")).toBe(
		"light",
	);
	expect(first.closest("[data-accent]")?.getAttribute("data-accent")).toBe(
		"violet",
	);
	expect(screen.getByText("MyAnimeList via Tenrai")).toBeTruthy();
	expect(first.textContent).toContain("1,234,567 members");
	expect(first.textContent).toContain("8.25/10");
	expect(first.textContent).toContain("Continuing");
	expect(first.className).toContain("focus-visible:outline");
	const img = first.querySelector("img");
	expect(img?.getAttribute("referrerpolicy")).toBe("no-referrer");
	expect(img?.getAttribute("loading")).toBe("lazy");
	if (img) fireEvent.error(img);
	expect(first.querySelector("img")).toBeNull();
	fireEvent.click(button("Specials"));
	const grid = screen.getByRole("list", { name: /Anime/ });
	expect(grid.className).toContain("grid-cols-2");
	const specials = within(grid).getAllByRole("button");
	expect(specials).toEqual([button(/First special/), button(/Next special/)]);
	expect(specials[0].textContent).toContain("0 members");
	expect(specials[0].textContent).toContain("0.00/10");
	expect(specials[1].textContent).toContain("Members unavailable");
	expect(specials[1].textContent).toContain("Not rated");
	fireEvent.click(button("Movies"));
	expect(screen.getByText(/No titles in this format/)).toBeTruthy();
	fireEvent.click(button("All"));
	expect(within(screen.getByRole("list")).getAllByRole("button")[0]).toBe(
		await lantern(),
	);
	expect(app.calls).toEqual([inventory, fall]);
});

test("sparse calendar skips gaps, preserves formats and only reads the settled season", async () => {
	const app = mount();
	await lantern();
	vi.useFakeTimers();
	fireEvent.click(button("TV"));
	fireEvent.click(button("Next season"));
	expect(app.url()).toBe("/anime?year=2027&season=winter&format=tv");
	expect(screen.queryByText("Continuing")).toBeNull();
	await advance(400);
	fireEvent.click(button("Next season"));
	expect(app.url()).toContain("2027&season=summer");
	await advance(400);
	fireEvent.change(screen.getByLabelText("Year"), {
		target: { value: "2028" },
	});
	expect((button("Next season") as HTMLButtonElement).disabled).toBe(true);
	expect(
		within(screen.getByLabelText("Season")).getAllByRole("option"),
	).toHaveLength(1);
	await advance(499);
	expect(app.calls).toEqual([inventory, fall]);
	await advance(1);
	expect(app.calls).toEqual([inventory, fall, `${inventory}/2028/summer`]);
	fireEvent.change(screen.getByLabelText("Year"), {
		target: { value: "2025" },
	});
	expect(app.url()).toContain("2025&season=spring&format=tv");
	expect((button("Previous season") as HTMLButtonElement).disabled).toBe(true);
	await act(() => app.router.navigate(-1));
	expect(app.url()).toContain("2028&season=summer&format=tv");
});

test("invalid URLs choose the earlier nearest published quarter by replacement", async () => {
	const app = mount(
		[],
		(url) =>
			url === inventory
				? json({ current: { year: 2027, season: "spring" }, seasons })
				: undefined,
		"/anime?year=bad&season=fall&format=bad",
	);
	await screen.findByText("No anime listed for this season.");
	expect(app.url()).toBe("/anime?year=2027&season=winter");
	expect(app.router.state.historyAction).toBe("REPLACE");
});

test("bare Anime and This season wait for Japan’s current quarter even with warm inventory", async () => {
	const fresh = deferred();
	let reads = 0;
	const app = mount([card], (url) => {
		if (url === inventory && ++reads > 1)
			return reads === 2
				? fresh.promise
				: json({ current: seasons[4], seasons });
	});
	await lantern();
	fireEvent.click(screen.getByRole("link", { name: "Anime" }));
	expect(app.url()).toBe("/anime");
	expect(screen.getByText("Loading seasons…")).toBeTruthy();
	fresh.resolve(json({ current: seasons[3], seasons }));
	await waitFor(() => expect(app.url()).toBe("/anime?year=2027&season=winter"));
	fireEvent.click(button("This season"));
	await waitFor(() => expect(app.url()).toBe("/anime?year=2027&season=summer"));
	await act(() => app.router.navigate(-1));
	expect(app.url()).toBe("/anime?year=2027&season=winter");
	expect(reads).toBe(3);
});

test("This season waits for the new quarter when offline until reconnect", async () => {
	const summer = "/anime?year=2026&season=summer";
	let reads = 0;
	const app = mount(
		[card],
		(url) => {
			if (url === inventory && ++reads === 2)
				return json({ current: seasons[3], seasons });
		},
		summer,
	);
	await lantern();
	onlineManager.setOnline(false);
	try {
		fireEvent.click(button("This season"));
		expect(app.url()).toBe(summer);
		expect(button("This season").getAttribute("aria-busy")).toBe("true");
		expect(reads).toBe(1);
	} finally {
		onlineManager.setOnline(true);
	}
	await waitFor(() => expect(app.url()).toBe("/anime?year=2027&season=winter"));
	expect(reads).toBe(2);
});

test("This season abandons matching before refreshing the calendar", async () => {
	const pending = deferred();
	const refresh = deferred();
	let reads = 0;
	const app = mount([card], (url) => {
		if (url === match) return pending.promise;
		if (url === inventory && ++reads === 2) return refresh.promise;
	});
	fireEvent.click(await lantern());
	fireEvent.click(button("This season"));
	expect(screen.queryByRole("list")).toBeNull();
	await act(async () => {
		pending.resolve(json({ target }));
	});
	expect(app.url()).toBe(seasonUrl);
	refresh.resolve(json({ current: seasons[3], seasons }));
	await waitFor(() => expect(app.url()).toBe("/anime?year=2027&season=winter"));
	expect(screen.queryByRole("dialog")).toBeNull();
});

test("late inventory and listing responses cannot replace an intervening selection", async () => {
	const fresh = deferred();
	const old = deferred();
	let reads = 0;
	const app = mount([card], (url) => {
		if (url === inventory && ++reads === 2) return fresh.promise;
		if (url === fall) return old.promise;
	});
	await screen.findByText("Loading anime…");
	fireEvent.click(button("This season"));
	fireEvent.click(button("Previous season"));
	await act(async () => {
		fresh.resolve(json({ current: seasons[3], seasons }));
		old.resolve(json({ entries: [{ ...card, title: "Old title" }] }));
	});
	await lantern();
	expect(app.url()).toBe("/anime?year=2026&season=summer");
	expect(screen.queryByRole("button", { name: /Old title/ })).toBeNull();
});

test.each([inventory, fall])(
	"%s reports loading, failure and successful empty reads distinctly",
	async (path) => {
		const load = deferred();
		let reads = 0;
		const app = mount([], (url) => {
			if (url === path)
				return ++reads === 1
					? load.promise
					: json(
							path === inventory
								? { current: seasons[2], seasons: [] }
								: { entries: [] },
						);
		});
		await screen.findByText(
			path === inventory ? "Loading seasons…" : "Loading anime…",
		);
		load.resolve(json({}, 502));
		fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
		await screen.findByText(
			path === inventory ? /No anime seasons/ : /No anime listed/,
		);
		expect(reads).toBe(2);
		if (path === inventory) expect(app.calls).toEqual([inventory, inventory]);
	},
);

test.each([inventory, fall, match])(
	"%s on 401 rechecks the current session, with no Search or Retry",
	async (path) => {
		const check = deferred();
		const app = mount([card], (url) => {
			if (url === path) return json({}, 401);
			if (url === me) return check.promise;
		});
		if (path === match) fireEvent.click(await lantern());
		await waitFor(() => expect(app.calls).toContain(me));
		if (path === match)
			expect((await lantern()).getAttribute("aria-busy")).toBe("false");
		else await screen.findByRole("alert");
		expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
		check.resolve(json({}, 401));
		await screen.findByRole("button", { name: "Continue with Plex" });
		expect(app.searches()).toEqual([]);
		expect(app.calls.filter((url) => url === path)).toHaveLength(1);
	},
);

test.each([inventory, fall, match])(
	"%s ignores a late 401 from a previous session",
	async (path) => {
		const late = deferred();
		let reads = 0;
		const app = mount([card], (url) => {
			if (url === path && ++reads === 1) return late.promise;
		});
		if (path === match) fireEvent.click(await lantern());
		await waitFor(() => expect(app.calls).toContain(path));
		await act(() =>
			setConfirmedSession(app.client, {
				...user,
				id: 2,
				display_name: "New viewer",
			}),
		);
		await screen.findByRole("button", { name: "New viewer" });
		await act(async () => {
			late.resolve(json({}, 401));
		});
		await lantern();
		expect(app.calls).not.toContain(me);
		expect(app.searches()).toEqual([]);
	},
);

test.each([inventory, fall])(
	"%s allows a manual retry once the session is confirmed valid",
	async (path) => {
		let reads = 0;
		const app = mount([card], (url) => {
			if (url === path && ++reads === 1) return json({}, 401);
		});
		fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
		await lantern();
		expect(app.calls).toContain(me);
		expect(reads).toBe(2);
		expect(app.searches()).toEqual([]);
	},
);

test.each([inventory, fall])(
	"%s restores the cached grid after a valid session recheck",
	async (path) => {
		const check = deferred();
		let reads = 0;
		const app = mount([card], (url) => {
			if (url === path && ++reads === 2) return json({}, 401);
			if (url === me) return check.promise;
		});
		await lantern();
		await act(() => app.client.invalidateQueries({ queryKey: ["anime"] }));
		await screen.findByText(/Checking your session/);
		expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
		expect(screen.queryByRole("list")).toBeNull();
		check.resolve(json(user));
		await screen.findByText(/Showing cached results/);
		expect(await lantern()).toBeTruthy();
		expect(app.url()).toBe(seasonUrl);
		expect(reads).toBe(2);
		fireEvent.click(button("Retry"));
		await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
		expect(reads).toBe(3);
	},
);

test.each([inventory, fall])(
	"%s hides cached results and Retry while session validation is paused",
	async (path) => {
		const check = deferred();
		let reads = 0;
		const app = mount([card], (url) => {
			if (url === path && ++reads === 2) {
				onlineManager.setOnline(false);
				return json({}, 401);
			}
			if (url === me) return check.promise;
		});
		await lantern();
		try {
			await act(() => app.client.invalidateQueries({ queryKey: ["anime"] }));
			await screen.findByRole("alert");
			expect(app.calls).not.toContain(me);
			expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
			expect(screen.queryByRole("list")).toBeNull();
		} finally {
			onlineManager.setOnline(true);
		}
		await waitFor(() => expect(app.calls).toContain(me));
		expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
		check.resolve(json(user));
		await lantern();
		expect(button("Retry")).toBeTruthy();
		expect(reads).toBe(2);
	},
);

test.each([inventory, fall])(
	"%s returning 502 alongside a 401 waits for manual retry",
	async (failed) => {
		const check = deferred();
		let refresh = false;
		const app = mount([card], (url) => {
			if (refresh && (url === inventory || url === fall))
				return json({}, url === failed ? 502 : 401);
			if (url === me) return check.promise;
		});
		await lantern();
		refresh = true;
		await act(() => app.client.invalidateQueries({ queryKey: ["anime"] }));
		await screen.findByText(/Checking your session/);
		expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
		check.resolve(json(user));
		await lantern();
		expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(2);
		expect(app.calls.filter((url) => url === failed)).toHaveLength(2);
	},
);

test("concurrent inventory and uncached listing 401s wait for manual retry", async () => {
	const check = deferred();
	let inventories = 0;
	let listings = 0;
	const app = mount(
		[card],
		(url) => {
			if (url === inventory && ++inventories === 2) return json({}, 401);
			if (url === fall && ++listings === 1) return json({}, 401);
			if (url === me) return check.promise.then((response) => response.clone());
		},
		"/anime?year=2026&season=summer",
	);
	await lantern();
	await act(() => app.router.navigate("/search"));
	await app.client.invalidateQueries({ queryKey: ["anime"] });
	await act(() => app.router.navigate(seasonUrl));
	await screen.findByText(/Checking your session/);
	expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
	check.resolve(json(user));
	const failure = await screen.findByText(/load the anime catalog/);
	expect(inventories).toBe(2);
	expect(listings).toBe(1);
	fireEvent.click(within(failure).getByRole("button", { name: "Retry" }));
	await lantern();
	expect(listings).toBe(2);
});

test("a still valid session remains on the grid after match 401", async () => {
	const app = mount([card], (url) =>
		url === match ? json({}, 401) : undefined,
	);
	fireEvent.click(await lantern());
	await waitFor(() => expect(app.calls).toEqual([inventory, fall, match, me]));
	expect((await lantern()).getAttribute("aria-busy")).toBe("false");
	expect(app.url()).toBe(seasonUrl);
});

test.each(["direct", "lookup"] as const)(
	"%s details and related navigation preserve the original scrolled card",
	async (resolution) => {
		const app = mount(
			[resolution === "direct" ? direct : card],
			(url) => (url === match ? json({ target }) : undefined),
			`${seasonUrl}&format=tv`,
		);
		const trigger = await lantern();
		const grid = trigger.closest("ul");
		expect(grid).toBeTruthy();
		vi.stubGlobal("scrollY", 1200);
		fireEvent.click(trigger);
		await screen.findByRole("dialog", { name: "Lantern" });
		expect(app.url()).toBe("/title/tv/8");
		expect(app.router.state.location.state).toMatchObject({
			animeSearch: "Lantern",
		});
		expect(app.calls.filter((url) => url === match)).toHaveLength(
			resolution === "lookup" ? 1 : 0,
		);
		expect(app.calls).not.toContain(request);
		fireEvent.click(button("Close"));
		await waitFor(() => expect(document.activeElement).toBe(trigger));
		expect(window.scrollY).toBe(1200);
		fireEvent.click(trigger);
		fireEvent.click(await screen.findByRole("link", { name: /Related/ }));
		await screen.findByText("Could not load this title.");
		expect(app.router.state.location.state).not.toHaveProperty("animeSearch");
		expect(screen.queryByRole("link", { name: /Find title/ })).toBeNull();
		fireEvent.click(button("Close"));
		await waitFor(() => expect(document.activeElement).toBe(trigger));
		expect(window.scrollY).toBe(1200);
		expect(app.url()).toBe(`${seasonUrl}&format=tv`);
		expect(trigger.closest("ul")).toBe(grid);
	},
);

test("a failed mapped detail offers prefilled Search", async () => {
	const app = mount([direct], (url) =>
		url.includes("/title/") ? json({}, 502) : undefined,
	);
	fireEvent.click(await lantern());
	fireEvent.click(
		await screen.findByRole("link", { name: "Find title in Search" }),
	);
	await screen.findByRole("searchbox");
	expect(app.url()).toBe("/search?q=Lantern");
});

test("busy matching stays focusable, ignores repeats and discards obsolete results", async () => {
	const late = deferred();
	const app = mount(
		[card, { ...direct, mal_id: 2, title: "Alternative" }],
		(url) => (url === match ? late.promise : undefined),
	);
	const trigger = await lantern();
	trigger.focus();
	fireEvent.click(trigger);
	fireEvent.click(trigger);
	expect(trigger.getAttribute("aria-busy")).toBe("true");
	expect(document.activeElement).toBe(trigger);
	expect(app.calls).toEqual([inventory, fall, match]);
	fireEvent.click(button(/Alternative/));
	await screen.findByRole("dialog");
	await act(async () => {
		late.resolve(json({ target: { media_type: "movie", id: 99 } }));
	});
	expect(app.url()).toBe("/title/tv/8");
});

test("a filter change abandons pending matches and their timeout", async () => {
	const late = deferred();
	const app = mount([card], (url) =>
		url === match ? late.promise : undefined,
	);
	fireEvent.click(await lantern());
	fireEvent.click(button("TV"));
	await act(async () => {
		late.resolve(json({ target }));
	});
	expect(app.url()).toBe(`${seasonUrl}&format=tv`);
	expect(app.calls).toEqual([inventory, fall, match]);
});

test.each([200, 404])(
	"match %i without a target runs normal Search without side effects",
	async (status) => {
		const app = mount([card], (url) =>
			url === match ? json({ target: null }, status) : undefined,
		);
		fireEvent.click(await lantern());
		await screen.findByText(/No results for/);
		expect(app.calls).toEqual([
			inventory,
			fall,
			match,
			"/api/v1/search?q=Lantern",
		]);
	},
);

test.each([
	["TV", "Morning Season 3 Part 2", "Morning"],
	["ONA", "Evening 2nd Season, Part 2", "Evening"],
	["ONA", "Unknown episodes Season 2", "Unknown episodes Season 2"],
	["Movie", "星 & Sun + Moon Part 2", "星 & Sun + Moon Part 2"],
	["OVA", "Dawn Season 2", "Dawn Season 2"],
	["Special", "Glow Part 2", "Glow Part 2"],
	["TV", "A".repeat(140), "A".repeat(100)],
] as const)(
	"unresolved %s uses the server's bounded query for %s",
	async (format, title, search_text) => {
		const app = mount([
			{ ...card, format, title, search_text, resolution: "search" },
		]);
		const trigger = await screen.findByRole("button", { name: /Find title/ });
		expect(trigger.textContent).toContain(title);
		fireEvent.click(trigger);
		expect(
			((await screen.findByRole("searchbox")) as HTMLInputElement).value,
		).toBe(search_text);
		expect(app.url()).toBe(
			`/search?${new URLSearchParams({ q: search_text })}`,
		);
		expect(app.calls).toEqual([
			inventory,
			fall,
			`/api/v1/search?q=${encodeURIComponent(search_text)}`,
		]);
	},
);

test.each([502, 503, "network", "timeout"])(
	"%s waits for manual Search across history and reload",
	async (failure) => {
		const stalled = deferred();
		let signal: AbortSignal | null | undefined;
		const app = mount([card], (url, init) => {
			if (url !== match) return;
			if (failure === "network") throw new TypeError("offline");
			if (failure === "timeout") {
				signal = init?.signal;
				return stalled.promise;
			}
			return json({}, Number(failure));
		});
		const trigger = await lantern();
		app.client.setQueryData(["search", "Lantern"], { results: [] });
		vi.useFakeTimers();
		fireEvent.click(trigger);
		if (failure === "timeout") {
			await advance(9999);
			expect(app.url()).toBe(seasonUrl);
			await advance(1);
			expect(signal?.aborted).toBe(true);
			await act(async () => {
				stalled.resolve(json({ target }));
			});
		}
		await advance(500);
		const retryUrl = app.url();
		expect(retryUrl).toBe("/search?q=Lantern&manual=1");
		expect(screen.getByText(/Matching failed/)).toBeTruthy();
		expect(screen.queryByText(/Searching|No results/)).toBeNull();
		await act(() => app.router.navigate(retryUrl, { replace: true }));
		await act(() => app.router.navigate(-1));
		await act(() => app.router.navigate(1));
		await advance(500);
		expect(app.searches()).toEqual([]);
		expect(app.url()).toBe(retryUrl);
		cleanup();
		const reload = mount([], undefined, retryUrl);
		await advance(500);
		expect(reload.searches()).toEqual([]);
		const input = screen.getByRole("searchbox");
		fireEvent.change(input, { target: { value: "New title" } });
		if (failure === 502 || failure === "timeout")
			fireEvent.click(button("Search"));
		else {
			await advance(299);
			expect(reload.searches()).toEqual([]);
			await advance(1);
		}
		await advance(500);
		expect(reload.searches()).toEqual(["/api/v1/search?q=New%20title"]);
		expect(reload.url()).toBe("/search?q=New+title");
		expect(reload.router.state.historyAction).toBe("REPLACE");
	},
);

test("whitespace alone does not resubmit a failed match", async () => {
	const path = "/search?q=Lantern&manual=1";
	const app = mount([], undefined, path);
	const input = screen.getByRole("searchbox");
	vi.useFakeTimers();
	fireEvent.change(input, { target: { value: " Lantern " } });
	await advance(500);
	expect(app.searches()).toEqual([]);
	expect(app.url()).toBe(path);
	fireEvent.click(button("Search"));
	await advance(500);
	expect(app.searches()).toEqual(["/api/v1/search?q=Lantern"]);
});

test("ordinary Search still debounces and an unchanged manual query submits once", async () => {
	const app = mount([], undefined, "/search?q=Lantern&manual=1");
	fireEvent.click(button("Search"));
	await waitFor(() =>
		expect(app.searches()).toEqual(["/api/v1/search?q=Lantern"]),
	);
	vi.useFakeTimers();
	const input = screen.getByRole("searchbox");
	fireEvent.change(input, { target: { value: "Old" } });
	await advance(250);
	fireEvent.change(input, { target: { value: "New" } });
	await advance(300);
	expect(app.searches()).toEqual([
		"/api/v1/search?q=Lantern",
		"/api/v1/search?q=New",
	]);
});

function viewport() {
	let notify!: (entries: IntersectionObserverEntry[]) => void;
	let nodes: Element[] = [];
	let margin: string | undefined;
	vi.stubGlobal(
		"IntersectionObserver",
		class {
			constructor(callback: typeof notify, options: IntersectionObserverInit) {
				notify = callback;
				margin = options.rootMargin;
				nodes = [];
			}
			observe(node: Element) {
				nodes.push(node);
			}
			disconnect() {}
		},
	);
	return (start: number, end: number) => {
		expect(margin).toBe(`${window.innerHeight}px 0px`);
		expect(nodes.length).toBeGreaterThanOrEqual(end);
		act(() =>
			notify(
				nodes.map(
					(target, i) =>
						({
							target,
							isIntersecting: i >= start && i < end,
						}) as IntersectionObserverEntry,
				),
			),
		);
	};
}

test("reconnect refreshes only badges still in range after offline scrolling", async () => {
	const view = viewport();
	const other = { ...target, id: 9 };
	const batches: AnimeTarget[][] = [];
	const app = mount(
		[direct, { ...direct, mal_id: 2, target: other }],
		(url, init) => {
			if (url !== availability) return;
			batches.push(JSON.parse(String(init?.body)).items);
			return json({});
		},
	);
	await screen.findByRole("list");
	app.client.setQueryData(animeAvailabilityKey("tv", 8), null, {
		updatedAt: 1,
	});
	onlineManager.setOnline(false);
	try {
		view(0, 1);
		view(1, 2);
		expect(batches).toEqual([]);
	} finally {
		onlineManager.setOnline(true);
	}
	await waitFor(() => expect(batches).toEqual([[other]]));
	view(0, 1);
	await waitFor(() => expect(batches).toEqual([[other], [target]]));
});

test("250 targets only batch new in-range IDs, including while pending or filtering", async () => {
	const view = viewport();
	const initial = deferred();
	const batches: AnimeTarget[][] = [];
	const cards = Array.from({ length: 250 }, (_, i) => ({
		...direct,
		mal_id: i + 1,
		title: `Entry ${i}`,
		target: { ...target, id: i + 1 },
	}));
	const app = mount(cards, (url, init) => {
		if (url !== availability) return;
		const { items } = JSON.parse(String(init?.body));
		batches.push(items);
		return batches.length === 1 ? initial.promise : json({});
	});
	await screen.findByRole("list");
	expect(app.calls).toEqual([inventory, fall]);
	view(0, 24);
	await waitFor(() => expect(batches.map((b) => b.length)).toEqual([24]));
	view(10, 34);
	await waitFor(() => expect(batches.map((b) => b.length)).toEqual([24, 10]));
	view(0, 34);
	await act(async () => {
		initial.resolve(json({}));
	});
	fireEvent.click(button("TV"));
	view(0, 34);
	view(34, 250);
	await waitFor(() =>
		expect(batches.map((b) => b.length)).toEqual([24, 10, 100, 100, 16]),
	);
	expect(batches.flat()).toEqual(cards.map((item) => item.target));
	expect(app.calls.filter((url) => url === fall)).toHaveLength(1);
});

test("shared series badges retain all entries in rank order even on Seerr failure", async () => {
	const view = viewport();
	const items: AnimeTarget[][] = [];
	const movie: AnimeTarget = { media_type: "movie", id: 8 };
	const app = mount(
		[
			direct,
			{ ...direct, mal_id: 2, title: "Part two" },
			{
				...direct,
				mal_id: 3,
				title: "Feature",
				target: movie,
				format: "Movie",
			},
			{ ...card, mal_id: 4, title: "Unmapped", resolution: "search" },
		],
		(url, init) => {
			if (url !== availability) return;
			items.push(JSON.parse(String(init?.body)).items);
			return items.length === 1
				? json({
						"tv:8": { known: true, status: "partial" },
						"movie:8": { known: true, status: "available" },
					})
				: json({}, 502);
		},
	);
	await lantern();
	view(0, 3);
	await screen.findAllByText("Partial");
	expect(items).toEqual([[target, movie]]);
	expect(screen.getAllByText("Series")).toHaveLength(2);
	expect(screen.getAllByText("Partial")).toHaveLength(2);
	expect(screen.getAllByText("Available")).toHaveLength(1);
	const grid = within(screen.getByRole("list"));
	expect(grid.getAllByRole("button")).toEqual([
		await lantern(),
		button(/Part two/),
		button(/Feature/),
		button(/Unmapped/),
	]);
	await act(() => app.client.invalidateQueries({ queryKey: ["availability"] }));
	await waitFor(() => expect(grid.getAllByText("Unknown")).toHaveLength(3));
	expect(grid.queryByText("Available")).toBeNull();
	expect(grid.getAllByRole("button")).toHaveLength(4);
	expect(app.searches()).toEqual([]);
});

test.each([false, true])(
	"a request refreshes visible badges with delayed first read = %s",
	async (delay) => {
		const initial = deferred();
		const view = viewport();
		const pending = { status: "pending", known: true };
		let requested = false;
		const app = mount([direct], (url, init) => {
			if (url === availability && delay && !requested) return initial.promise;
			if (url === availability)
				return json({
					"tv:8": requested
						? pending
						: { known: true, status: "not_requested" },
				});
			if (url === "/api/v1/title/tv/8")
				return json({
					...detail,
					availability: { status: "not_requested", known: true },
				});
			if (url === request) {
				requested = true;
				expect(JSON.parse(String(init?.body))).toEqual({
					media_type: "tv",
					tmdb_id: 8,
				});
				return json({ status: "ok", availability: pending });
			}
		});
		const trigger = await lantern();
		view(0, 1);
		await waitFor(() => expect(app.calls).toContain(availability));
		fireEvent.click(trigger);
		await waitFor(() =>
			expect((button("Request") as HTMLButtonElement).disabled).toBe(false),
		);
		expect(requested).toBe(false);
		fireEvent.click(button("Request"));
		await screen.findByText(/Requested ✓/);
		if (delay) {
			await act(async () => {
				initial.resolve(
					json({ "tv:8": { known: true, status: "not_requested" } }),
				);
			});
		}
		await within(trigger).findByText("Requested");
		expect(app.calls.filter((url) => url === availability)).toHaveLength(2);
	},
);

test.each([inventory, fall])(
	"%s keeps an explicit cached grid on transient refresh failure",
	async (path) => {
		const check = deferred();
		let offline = false;
		const app = mount(
			[card],
			(url) => {
				if (offline && url === path) return json({}, 502);
				if (url === me) return check.promise;
			},
			seasonUrl,
		);
		await lantern();
		await act(() => app.router.navigate("/search"));
		await act(() =>
			app.client.invalidateQueries({
				queryKey: ["anime"],
				refetchType: "none",
			}),
		);
		offline = true;
		await act(() => app.router.navigate(-1));
		await screen.findByText(/Showing cached results/);
		const trigger = await lantern();
		trigger.focus();
		const validation = app.client.invalidateQueries({ queryKey: ME_QUERY_KEY });
		await waitFor(() =>
			expect(screen.queryByRole("button", { name: "Retry" })).toBeNull(),
		);
		expect(document.activeElement).toBe(trigger);
		check.resolve(json(user));
		await validation;
		await screen.findByRole("button", { name: "Retry" });
		expect(document.activeElement).toBe(trigger);
		expect(button("This season")).toBeTruthy();
		offline = false;
		fireEvent.click(button("Retry"));
		await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
		expect(app.url()).toBe(seasonUrl);
	},
);

test.each([200, 502])(
	"Forward to details cancels a pending match before its %i reply",
	async (status) => {
		const late = deferred();
		let signal: AbortSignal | null | undefined;
		const app = mount(
			[card, { ...direct, mal_id: 2, title: "Alternative" }],
			(url, init) => {
				if (url !== match) return;
				signal = init?.signal;
				return late.promise;
			},
		);
		await lantern();
		fireEvent.click(button(/Alternative/));
		await screen.findByRole("dialog");
		await act(() => app.router.navigate(-1));
		fireEvent.click(await lantern());
		// MemoryRouter does not dispatch the browser's history event.
		fireEvent(window, new PopStateEvent("popstate"));
		await act(() => app.router.navigate(1));
		expect(signal?.aborted).toBe(true);
		await act(async () => {
			late.resolve(json({ target: { media_type: "movie", id: 99 } }, status));
		});
		expect(app.url()).toBe("/title/tv/8");
		expect(app.searches()).toEqual([]);
	},
);

test("a keystroke during Search URL replacement survives the navigation", async () => {
	const app = mount([], undefined, "/search");
	const input = screen.getByRole("searchbox") as HTMLInputElement;
	const unsubscribe = app.router.subscribe(({ location }) => {
		if (location.search === "?q=lan")
			input.dispatchEvent(
				createEvent.change(input, { target: { value: "lant" } }),
			);
	});
	vi.useFakeTimers();
	fireEvent.change(input, { target: { value: "lan" } });
	await advance(300);
	unsubscribe();
	expect(input.value).toBe("lant");
	await advance(300);
	expect(app.url()).toBe("/search?q=lant");
	expect(app.searches().at(-1)).toBe("/api/v1/search?q=lant");
});
