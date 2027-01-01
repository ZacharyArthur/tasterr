import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
	cleanup,
	fireEvent,
	render,
	screen,
	waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { setUpdateAvailable } from "./components/UpdateNotice";
import { setConfirmedSession } from "./lib/auth";

afterEach(() => {
	cleanup();
	setUpdateAvailable(false);
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

const USER = {
	id: 1,
	display_name: "Viewer",
	avatar_url: null,
	is_admin: false,
};
const USER_B = {
	id: 2,
	display_name: "Viewer B",
	avatar_url: null,
	is_admin: false,
};
const HOME = {
	hero: [],
	rails: [
		{ id: "trending", title: "Trending Now", kind: "standard", items: [] },
	],
};
const HOME_B = {
	hero: [],
	rails: [{ id: "for-b", title: "For Viewer B", kind: "standard", items: [] }],
};
const RAILS = { rails: [], next_cursor: null };
const CONFIG = {
	seerr_configured: false,
	plex_login_enabled: true,
	local_login_enabled: true,
	appearance: { theme: "dark", accent: "crimson" },
};

const USER_A_QUERY_DATA = [
	[["home"], HOME],
	[["rails"], { pages: [RAILS], pageParams: [0] }],
	[["title", "movie", 7], { owner: "A", watchlisted: true }],
	[["search", "private"], { owner: "A" }],
	[["config"], CONFIG],
	[["availability", ["movie:7"]], { owner: "A" }],
	[["explain", "movie", 7], { reasons: ["Viewer A's taste"] }],
	[["taste-onboarding", USER.id], { state: "done" }],
	[["household-members", USER.id], [{ id: USER.id, display_name: "Viewer A" }]],
	[["admin", "settings"], { owner: "A" }],
	[["admin", "regions"], { owner: "A" }],
	[["admin", "services", "US"], { owner: "A" }],
] as const;

function jsonResponse(body: unknown, status = 200): Response {
	return { ok: status < 400, status, json: async () => body } as Response;
}

function renderApp(
	initialEntry = "/",
	queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	}),
) {
	const fetch = window.fetch;
	vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
		String(input) === "/api/v1/auth/methods"
			? Promise.resolve(
					jsonResponse({ plex: true, jellyfin: true, seerr: true }),
				)
			: fetch(input, init),
	);
	render(
		<QueryClientProvider client={queryClient}>
			<MemoryRouter initialEntries={[initialEntry]}>
				<App />
			</MemoryRouter>
		</QueryClientProvider>,
	);
	return queryClient;
}

function primeUserAQueries(queryClient: QueryClient) {
	queryClient.setQueryData(["auth", "me"], USER);
	for (const [queryKey, data] of USER_A_QUERY_DATA) {
		queryClient.setQueryData(queryKey, data);
	}
}

function expectUserAQueriesRemoved(queryClient: QueryClient) {
	for (const [queryKey] of USER_A_QUERY_DATA) {
		expect(queryClient.getQueryData(queryKey)).toBeUndefined();
	}
}

function deferred<T>() {
	let resolve!: (value: T) => void;
	const promise = new Promise<T>((done) => {
		resolve = done;
	});
	return { promise, resolve };
}

test("the account URL renders connected accounts through the shell router", async () => {
	vi.stubGlobal(
		"fetch",
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/auth/me") return jsonResponse(USER);
			if (url === "/api/v1/account")
				return jsonResponse({
					providers: [],
					taste_sources: {
						seerr: true,
						plex: true,
						jellyfin: true,
						browsing: true,
					},
				});
			if (url === "/api/v1/config") return jsonResponse(CONFIG);
			return jsonResponse({ state: "done" });
		}),
	);
	renderApp("/account");
	expect(
		await screen.findByRole("heading", { name: "Connected accounts" }),
	).toBeTruthy();
	expect(screen.queryByText("Trending Now")).toBeNull();
});

test("a non-admin direct settings URL redirects before protected data is fetched", async () => {
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/me") return jsonResponse(USER);
		if (url === "/api/v1/home") return jsonResponse(HOME);
		if (url === "/api/v1/config")
			return jsonResponse({
				seerr_configured: false,
				plex_login_enabled: false,
				local_login_enabled: false,
				appearance: { theme: "dark", accent: "crimson" },
			});
		return jsonResponse(RAILS);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/settings");
	expect(await screen.findByText("Trending Now")).toBeTruthy();
	expect(
		fetchMock.mock.calls.some(([url]) => String(url) === "/api/v1/settings"),
	).toBe(false);
});

test("authenticated shell applies only bounded appearance attributes", async () => {
	vi.stubGlobal(
		"fetch",
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/auth/me") return jsonResponse(USER);
			if (url === "/api/v1/home") return jsonResponse(HOME);
			if (url === "/api/v1/config")
				return jsonResponse({
					appearance: { theme: "light", accent: "azure" },
				});
			return jsonResponse(RAILS);
		}),
	);
	renderApp();
	const shell = (await screen.findByText("Trending Now")).closest(
		"[data-theme]",
	);
	expect(shell?.getAttribute("data-theme")).toBe("light");
	expect(shell?.getAttribute("data-accent")).toBe("azure");
	expect(localStorage.length).toBe(0);
});

test("one update notice survives loading, backend failure and sign-in", async () => {
	const session = deferred<Response>();
	vi.stubGlobal("fetch", async (input: RequestInfo | URL) =>
		String(input) === "/api/v1/auth/me" ? session.promise : jsonResponse(RAILS),
	);
	setUpdateAvailable(true);
	const client = renderApp();
	const reload = () => screen.getByRole("button", { name: "Reload now" });
	expect(screen.getByText("Loading…")).toBeTruthy();
	expect(reload()).toBeTruthy();
	session.resolve(jsonResponse({}, 503));
	await screen.findByText("Backend unreachable");
	expect(reload()).toBeTruthy();
	await setConfirmedSession(client, null);
	await screen.findByRole("button", { name: "Continue with Plex" });
	expect(reload()).toBeTruthy();
	await setConfirmedSession(client, USER);
	await screen.findByText("Sign out");
	expect(reload().closest("#shell-background header")).toBeTruthy();
});

test("unauthenticated visitors see the login screen only", async () => {
	vi.stubGlobal(
		"fetch",
		vi.fn(async () => jsonResponse({ detail: "Not authenticated" }, 401)),
	);
	renderApp();
	expect(
		await screen.findByRole("button", { name: "Continue with Plex" }),
	).toBeTruthy();
	expect(screen.queryByText("Sign out")).toBeNull();
});

test("authenticated users see the routed browse shell", async () => {
	vi.stubGlobal(
		"fetch",
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/auth/me") return jsonResponse(USER);
			if (url === "/api/v1/home") return jsonResponse(HOME);
			return jsonResponse(RAILS);
		}),
	);
	renderApp();
	expect(await screen.findByRole("button", { name: "Viewer" })).toBeTruthy();
	expect(await screen.findByText("Trending Now")).toBeTruthy();
	expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
	expect(screen.getByText(/not endorsed or certified/)).toBeTruthy(); // TMDB attribution
	expect(screen.getByRole("img", { name: "TMDB" })).toBeTruthy(); // TMDB logo
	expect(
		screen.queryByRole("button", { name: "Continue with Plex" }),
	).toBeNull();
});

test("logout returns to the login screen", async () => {
	let signedIn = true;
	vi.stubGlobal(
		"fetch",
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/auth/logout") {
				signedIn = false;
				return jsonResponse(null, 204);
			}
			if (url === "/api/v1/auth/me") {
				return signedIn
					? jsonResponse(USER)
					: jsonResponse({ detail: "no" }, 401);
			}
			if (url === "/api/v1/home") return jsonResponse(HOME);
			return jsonResponse(RAILS);
		}),
	);
	renderApp();
	fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
	expect(
		await screen.findByRole("button", { name: "Continue with Plex" }),
	).toBeTruthy();
});

test.each(["local", "jellyfin"])(
	"%s account switch clears user A data and blocks a late query",
	async (method) => {
		const queryClient = new QueryClient({
			defaultOptions: { queries: { retry: false } },
		});
		primeUserAQueries(queryClient);
		const lateUserAHome = deferred<typeof HOME>();
		const lateUserACompleted = deferred<void>();
		const userBLogin = deferred<Response>();
		const userBHome = deferred<Response>();
		const lateRequest = queryClient
			.fetchQuery({
				queryKey: ["home"],
				queryFn: async () => {
					const home = await lateUserAHome.promise;
					lateUserACompleted.resolve(undefined);
					return home;
				},
			})
			.catch(() => undefined);
		expect(queryClient.getQueryState(["home"])?.fetchStatus).toBe("fetching");
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/auth/logout") return jsonResponse(null, 204);
			if (url === `/api/v1/auth/${method}`) return userBLogin.promise;
			if (url === "/api/v1/home") return userBHome.promise;
			if (url === "/api/v1/config") return jsonResponse(CONFIG);
			if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
			if (url === "/api/v1/taste-onboarding")
				return jsonResponse({ state: "done" });
			throw new Error(`unexpected fetch: ${url}`);
		});
		vi.stubGlobal("fetch", fetchMock);
		renderApp("/", queryClient);

		const signOut = await screen.findByRole("button", { name: "Sign out" });
		expect(
			queryClient
				.getQueryCache()
				.find({ queryKey: ["home"] })
				?.getObserversCount(),
		).toBeGreaterThan(0);
		expect(queryClient.getQueryState(["home"])?.fetchStatus).toBe("fetching");
		fireEvent.click(signOut);
		await screen.findByRole("button", { name: "Continue with Plex" });
		expectUserAQueriesRemoved(queryClient);
		expect(queryClient.getQueryData(["auth", "me"])).toBeNull();

		fireEvent.click(
			await screen.findByRole("button", {
				name:
					method === "jellyfin"
						? "Continue with Jellyfin"
						: "Continue with Seerr",
			}),
		);
		fireEvent.change(
			screen.getByLabelText(method === "jellyfin" ? "Username" : "Email"),
			{
				target: { value: "viewer-b@example.test" },
			},
		);
		fireEvent.change(screen.getByLabelText("Password"), {
			target: { value: "password" },
		});
		fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
		await waitFor(() =>
			expect(fetchMock).toHaveBeenCalledWith(
				`/api/v1/auth/${method}`,
				expect.objectContaining({ method: "POST" }),
			),
		);
		expectUserAQueriesRemoved(queryClient);
		expect(queryClient.getQueryData(["auth", "me"])).toBeNull();

		userBLogin.resolve(jsonResponse(USER_B));
		expect(
			await screen.findByRole("button", { name: "Viewer B" }),
		).toBeTruthy();
		lateUserAHome.resolve({
			hero: [],
			rails: [
				{
					id: "private-a",
					title: "Viewer A Private",
					kind: "standard",
					items: [],
				},
			],
		});
		await lateUserACompleted.promise;
		await lateRequest;
		expect(queryClient.getQueryData(["home"])).toBeUndefined();
		expect(
			screen.queryByRole("button", { name: "Viewer A Private" }),
		).toBeNull();

		userBHome.resolve(jsonResponse(HOME_B));
		expect(await screen.findByText("For Viewer B")).toBeTruthy();
	},
);

test("Plex account switch clears user A data before user B arrives", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	primeUserAQueries(queryClient);
	const plexPoll = deferred<Response>();
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/logout") return jsonResponse(null, 204);
		if (url === "/api/v1/auth/plex/pin")
			return jsonResponse({
				pin_id: "opaque-handle",
				auth_url: "https://app.plex.tv/auth#?x",
			});
		if (url === "/api/v1/auth/plex/pin/poll") return plexPoll.promise;
		if (url === "/api/v1/home") return jsonResponse(HOME_B);
		if (url === "/api/v1/config") return jsonResponse(CONFIG);
		if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	vi.stubGlobal(
		"open",
		vi.fn(() => null),
	);
	vi.spyOn(window, "focus").mockImplementation(() => undefined);
	renderApp("/", queryClient);

	fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
	fireEvent.click(
		await screen.findByRole("button", { name: "Continue with Plex" }),
	);
	await waitFor(() =>
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/v1/auth/plex/pin/poll",
			expect.objectContaining({ method: "POST" }),
		),
	);
	expectUserAQueriesRemoved(queryClient);
	expect(queryClient.getQueryData(["auth", "me"])).toBeNull();

	plexPoll.resolve(jsonResponse({ status: "ok", user: USER_B }));
	expect(await screen.findByRole("button", { name: "Viewer B" })).toBeTruthy();
	expect(queryClient.getQueryData(["auth", "me"])).toEqual(USER_B);
});

test("initial and same-user auth resolutions preserve existing queries", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	queryClient.setQueryData(["before-auth"], { keep: true });
	let meReads = 0;
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/me") {
			meReads += 1;
			return jsonResponse(
				meReads === 1 ? USER : { ...USER, display_name: "Viewer refreshed" },
			);
		}
		if (url === "/api/v1/home") return jsonResponse(HOME);
		if (url === "/api/v1/config") return jsonResponse(CONFIG);
		if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/", queryClient);

	expect(await screen.findByRole("button", { name: "Viewer" })).toBeTruthy();
	expect(queryClient.getQueryData(["before-auth"])).toEqual({ keep: true });
	queryClient.setQueryData(["same-user"], { keep: true });

	await queryClient.refetchQueries({ queryKey: ["auth", "me"] });
	expect(
		await screen.findByRole("button", { name: "Viewer refreshed" }),
	).toBeTruthy();
	expect(queryClient.getQueryData(["before-auth"])).toEqual({ keep: true });
	expect(queryClient.getQueryData(["same-user"])).toEqual({ keep: true });
});

test("a cancelled auth refresh cannot clear the newer session", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	const oldMe = deferred<Response>();
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/me") return oldMe.promise;
		if (url === "/api/v1/home") return jsonResponse(HOME_B);
		if (url === "/api/v1/config") return jsonResponse(CONFIG);
		if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/", queryClient);

	expect(await screen.findByText("Loading…")).toBeTruthy();
	await waitFor(() =>
		expect(fetchMock).toHaveBeenCalledWith("/api/v1/auth/me", undefined),
	);
	await setConfirmedSession(queryClient, USER_B);
	expect(await screen.findByRole("button", { name: "Viewer B" })).toBeTruthy();
	queryClient.setQueryData(["session-b"], { owner: "B" });

	oldMe.resolve(jsonResponse(USER));
	await new Promise((resolve) => setTimeout(resolve, 0));
	expect(queryClient.getQueryData(["auth", "me"])).toEqual(USER_B);
	expect(queryClient.getQueryData(["session-b"])).toEqual({ owner: "B" });
	expect(screen.getByRole("button", { name: "Viewer B" })).toBeTruthy();
});

test("auth refresh clears user A data before publishing user B", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	primeUserAQueries(queryClient);
	const userBMe = deferred<Response>();
	const userBHome = deferred<Response>();
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/me") return userBMe.promise;
		if (url === "/api/v1/home") return userBHome.promise;
		if (url === "/api/v1/config") return jsonResponse(CONFIG);
		if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/", queryClient);
	expect(await screen.findByRole("button", { name: "Viewer" })).toBeTruthy();
	expect(screen.getByText("Trending Now")).toBeTruthy();

	const refresh = queryClient.refetchQueries({ queryKey: ["auth", "me"] });
	await waitFor(() =>
		expect(fetchMock).toHaveBeenCalledWith("/api/v1/auth/me", undefined),
	);
	userBMe.resolve(jsonResponse(USER_B));
	await refresh;
	expect(await screen.findByRole("button", { name: "Viewer B" })).toBeTruthy();
	expect(queryClient.getQueryData(["home"])).toBeUndefined();
	expect(queryClient.getQueryData(["title", "movie", 7])).toBeUndefined();
	expect(queryClient.getQueryData(["explain", "movie", 7])).toBeUndefined();
	expect(
		queryClient.getQueryData(["taste-onboarding", USER.id]),
	).toBeUndefined();
	expect(queryClient.getQueryData(["admin", "settings"])).toBeUndefined();
	expect(screen.queryByText("Trending Now")).toBeNull();

	userBHome.resolve(jsonResponse(HOME_B));
	expect(await screen.findByText("For Viewer B")).toBeTruthy();
});

test("switching administrators clears Plex routes, drafts and late tests", async () => {
	const admin = { ...USER, is_admin: true };
	const adminB = { ...USER_B, is_admin: true };
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	queryClient.setQueryData(["auth", "me"], admin);
	const plexTest = {
		target: "plex",
		ok: true,
		detail: "Connection successful",
		plex_status: { health: "working", last_success_ms: 21 },
		plex_routes: [
			{
				label: "Server 1, Local 1",
				route_id: "a".repeat(64),
				latency_ms: 21,
			},
		],
	};
	const lateTest = deferred<Response>();
	let tests = 0;
	vi.stubGlobal(
		"fetch",
		vi.fn(async (input: RequestInfo | URL) => {
			const url = String(input);
			if (url === "/api/v1/connection-test") {
				tests += 1;
				return tests === 1 ? jsonResponse(plexTest) : lateTest.promise;
			}
			if (url === "/api/v1/settings")
				return jsonResponse({
					settings: {
						region: "US",
						language: "en-US",
						service_ids: [],
						disabled_rail_types: [],
						plex_route: null,
					},
					rail_types: [],
					configured_sign_in_methods: ["plex"],
					sign_in_link_counts: [],
					plex_status: { health: "untested", last_success_ms: null },
				});
			if (url === "/api/v1/regions") return jsonResponse({ regions: [] });
			if (url === "/api/v1/languages") return jsonResponse({ languages: [] });
			if (url.startsWith("/api/v1/services"))
				return jsonResponse({ region: "US", services: [] });
			if (url === "/api/v1/config") return jsonResponse(CONFIG);
			return jsonResponse({});
		}),
	);
	renderApp("/settings", queryClient);
	const runTest = await screen.findByRole("button", { name: "Test Plex" });
	fireEvent.click(runTest);
	fireEvent.click(
		await screen.findByRole("radio", { name: "Server 1, Local 1: 21 ms" }),
	);
	expect(screen.getByText("Health: Working")).toBeTruthy();

	await setConfirmedSession(queryClient, adminB);
	expect(await screen.findByRole("button", { name: "Viewer B" })).toBeTruthy();
	expect(await screen.findByText("Health: Untested")).toBeTruthy();
	expect(screen.queryByText(/Server 1, Local 1/)).toBeNull();
	expect(screen.queryByText(/^Save settings to use the selected/)).toBeNull();

	fireEvent.click(screen.getByRole("button", { name: "Test Plex" }));
	await waitFor(() => expect(tests).toBe(2));
	await setConfirmedSession(queryClient, admin);
	expect(await screen.findByRole("button", { name: "Viewer" })).toBeTruthy();
	expect(await screen.findByText("Health: Untested")).toBeTruthy();
	lateTest.resolve(jsonResponse(plexTest));
	await new Promise((resolve) => setTimeout(resolve, 0));
	expect(screen.getByText("Health: Untested")).toBeTruthy();
	expect(screen.queryByText(/Server 1, Local 1/)).toBeNull();
});

test("a late logout response cannot replace a newer confirmed user", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	primeUserAQueries(queryClient);
	const lateLogout = deferred<Response>();
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/logout") return lateLogout.promise;
		if (url === "/api/v1/auth/me")
			return jsonResponse({ detail: "Not authenticated" }, 401);
		if (url === "/api/v1/auth/local") return jsonResponse(USER_B);
		if (url === "/api/v1/home") return jsonResponse(HOME_B);
		if (url === "/api/v1/config") return jsonResponse(CONFIG);
		if (url === "/api/v1/rails?cursor=0") return jsonResponse(RAILS);
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/", queryClient);

	fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
	await waitFor(() =>
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/v1/auth/logout",
			expect.objectContaining({ method: "POST" }),
		),
	);
	await queryClient.refetchQueries({ queryKey: ["auth", "me"] });
	await screen.findByRole("button", { name: "Continue with Plex" });

	fireEvent.click(
		await screen.findByRole("button", { name: "Continue with Seerr" }),
	);
	fireEvent.change(screen.getByLabelText("Email"), {
		target: { value: "viewer-b@example.test" },
	});
	fireEvent.change(screen.getByLabelText("Password"), {
		target: { value: "password" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
	expect(await screen.findByRole("button", { name: "Viewer B" })).toBeTruthy();

	lateLogout.resolve(jsonResponse(null, 204));
	await new Promise((resolve) => setTimeout(resolve, 0));
	expect(queryClient.getQueryData(["auth", "me"])).toEqual(USER_B);
	expect(screen.getByRole("button", { name: "Viewer B" })).toBeTruthy();
	expect(
		screen.queryByRole("button", { name: "Continue with Plex" }),
	).toBeNull();
});

test("failed logout preserves the confirmed session and its cache", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	primeUserAQueries(queryClient);
	const logoutFailure = deferred<Response>();
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = String(input);
		if (url === "/api/v1/auth/logout") return logoutFailure.promise;
		if (url === "/api/v1/taste-onboarding")
			return jsonResponse({ state: "done" });
		throw new Error(`unexpected fetch: ${url}`);
	});
	vi.stubGlobal("fetch", fetchMock);
	renderApp("/", queryClient);

	fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
	await waitFor(() =>
		expect(
			(screen.getByRole("button", { name: "Sign out" }) as HTMLButtonElement)
				.disabled,
		).toBe(true),
	);
	logoutFailure.resolve(jsonResponse({ detail: "Logout failed" }, 503));
	await waitFor(() =>
		expect(
			(screen.getByRole("button", { name: "Sign out" }) as HTMLButtonElement)
				.disabled,
		).toBe(false),
	);
	expect(queryClient.getQueryData(["auth", "me"])).toEqual(USER);
	expect(queryClient.getQueryData(["title", "movie", 7])).toEqual({
		owner: "A",
		watchlisted: true,
	});
	expect(screen.getByRole("button", { name: "Viewer" })).toBeTruthy();
});

test("failed local login preserves the confirmed signed-out state and cache", async () => {
	const queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	});
	queryClient.setQueryData(["auth", "me"], null);
	queryClient.setQueryData(["pre-login"], "keep");
	vi.stubGlobal(
		"fetch",
		vi.fn(async () =>
			jsonResponse({ detail: "Invalid email or password" }, 401),
		),
	);
	renderApp("/", queryClient);

	fireEvent.click(
		await screen.findByRole("button", { name: "Continue with Seerr" }),
	);
	fireEvent.change(screen.getByLabelText("Email"), {
		target: { value: "viewer-b@example.test" },
	});
	fireEvent.change(screen.getByLabelText("Password"), {
		target: { value: "wrong" },
	});
	fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

	expect(await screen.findByText("Invalid email or password")).toBeTruthy();
	expect(queryClient.getQueryData(["auth", "me"])).toBeNull();
	expect(queryClient.getQueryData(["pre-login"])).toBe("keep");
});
