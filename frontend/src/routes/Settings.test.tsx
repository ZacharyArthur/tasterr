import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
	act,
	cleanup,
	fireEvent,
	render,
	screen,
	waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import type { IntegrationsResponse } from "../lib/api";
import { setConfirmedSession } from "../lib/auth";
import { Settings } from "./Settings";

afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

const SETTINGS = {
	configured_sign_in_methods: ["plex", "jellyfin", "seerr"],
	sign_in_link_counts: [],
	settings: {
		region: "US",
		language: "en-US",
		service_ids: [8],
		disabled_rail_types: [],
		disabled_sign_in_methods: [],
		appearance: { theme: "dark", accent: "crimson" },
		hide_library_items: false,
		hide_watched_items: true,
		excluded_service_ids: [],
	},
	rail_types: [
		{ id: "popular", label: "Popular" },
		{ id: "genres", label: "Genres" },
	],
};
const REGIONS = {
	regions: [
		{ code: "US", name: "United States" },
		{ code: "GB", name: "United Kingdom" },
	],
};
const SERVICES = {
	region: "US",
	services: [
		{ provider_id: 8, name: "Netflix", logo_path: null, display_priority: 1 },
		{
			provider_id: 9,
			name: "Prime Video",
			logo_path: null,
			display_priority: 2,
		},
	],
};

function response(body: unknown, status = 200): Response {
	return { ok: status < 400, status, json: async () => body } as Response;
}

function renderSettings(
	fetchMock: ReturnType<typeof vi.fn>,
	queryClient = new QueryClient({
		defaultOptions: { queries: { retry: false } },
	}),
) {
	vi.stubGlobal("fetch", fetchMock);
	render(
		<QueryClientProvider client={queryClient}>
			<MemoryRouter>
				<Settings />
			</MemoryRouter>
		</QueryClientProvider>,
	);
	return queryClient;
}

function deferred<T>() {
	let resolve!: (value: T) => void;
	const promise = new Promise<T>((done) => {
		resolve = done;
	});
	return { promise, resolve };
}

function routeAdminFetch() {
	return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
		const url = String(input);
		if (url === "/api/v1/settings" && init?.method === "PUT") {
			return response({ ...SETTINGS, settings: JSON.parse(String(init.body)) });
		}
		if (url === "/api/v1/settings") return response(SETTINGS);
		if (url === "/api/v1/integrations")
			return response({
				seerr: {
					configured: true,
					media_server: "unknown",
					plex: null,
					jellyfin: null,
					local: null,
				},
				plex_server_pinned: false,
				jellyfin_configured: true,
			});
		if (url === "/api/v1/regions") return response(REGIONS);
		if (url === "/api/v1/languages")
			return response({ languages: ["en-US", "es-ES"] });
		if (url.includes("/api/v1/services"))
			return response({
				...SERVICES,
				region: url.endsWith("GB") ? "GB" : "US",
			});
		if (url === "/api/v1/connection-test")
			return response({
				target: "tmdb",
				ok: true,
				detail: "Connection successful",
			});
		return response({});
	});
}

test("all four connection checks render readable labels and returned details", async () => {
	const base = routeAdminFetch();
	const fetchMock = vi.fn(
		async (input: RequestInfo | URL, init?: RequestInit) => {
			if (String(input) === "/api/v1/connection-test") {
				const { target } = JSON.parse(String(init?.body)) as { target: string };
				return response({
					target,
					ok: target !== "jellyfin",
					detail: "Returned detail",
				});
			}
			return base(input, init);
		},
	);
	renderSettings(fetchMock);
	for (const label of ["TMDB", "Seerr", "Plex", "Jellyfin"]) {
		fireEvent.click(
			await screen.findByRole("button", { name: `Test ${label}` }),
		);
		expect(await screen.findByText(`${label}: Returned detail`)).toBeTruthy();
	}
});

test.each([
	{
		server: "jellyfin",
		plex: false,
		jellyfin: true,
		local: true,
		pinned: false,
		configured: true,
		warnings: [true, false, false],
	},
	{
		server: "plex",
		plex: true,
		jellyfin: false,
		local: true,
		pinned: true,
		configured: true,
		warnings: [false, true, false],
	},
	{
		server: "plex",
		plex: true,
		jellyfin: false,
		local: false,
		pinned: true,
		configured: true,
		warnings: [false, true, true],
	},
	{
		server: "unknown",
		plex: null,
		jellyfin: null,
		local: null,
		pinned: false,
		configured: true,
		warnings: [false, false, false],
	},
	{
		server: "plex",
		plex: true,
		jellyfin: false,
		local: false,
		pinned: true,
		configured: false,
		warnings: [false, false, false],
	},
] as const)(
	"Seerr integration warnings: $server / local $local",
	async (values) => {
		const summary: IntegrationsResponse = {
			seerr: {
				configured: true,
				media_server: values.server,
				plex: values.plex,
				jellyfin: values.jellyfin,
				local: values.local,
			},
			plex_server_pinned: values.pinned,
			jellyfin_configured: values.configured,
		};
		const base = routeAdminFetch();
		renderSettings(
			vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
				String(input) === "/api/v1/integrations"
					? response(summary)
					: base(input, init),
			),
		);
		expect(
			await screen.findByRole("heading", { name: "Seerr integration" }),
		).toBeTruthy();
		expect(screen.getByText(`Media server: ${values.server}`)).toBeTruthy();
		for (const [index, text] of [
			/Plex sign-in and Plex linking will fail/,
			/Members who only use Jellyfin need/,
			/These members cannot request unless/,
		].entries()) {
			expect(!!screen.queryByText(text)).toBe(values.warnings[index]);
		}
		if (values.server === "unknown")
			expect(
				screen.getByText(
					/Plex login: Unknown; Jellyfin login: Unknown; Local login: Unknown/,
				),
			).toBeTruthy();
	},
);

test("initializes the complete draft and saves only the typed runtime document", async () => {
	const fetchMock = routeAdminFetch();
	const queryClient = renderSettings(fetchMock);
	expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
	expect((screen.getByLabelText("Region") as HTMLSelectElement).value).toBe(
		"US",
	);
	expect(
		((await screen.findByLabelText("Netflix")) as HTMLInputElement).checked,
	).toBe(true);

	fireEvent.click(screen.getByLabelText("Prime Video"));
	fireEvent.click(screen.getByLabelText("Popular"));
	fireEvent.click(screen.getByLabelText("light"));
	fireEvent.click(screen.getByLabelText("Azure"));
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));

	expect(await screen.findByText("Settings saved.")).toBeTruthy();
	const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(put?.[1]?.body))).toEqual({
		region: "US",
		language: "en-US",
		service_ids: [8, 9],
		disabled_rail_types: ["popular"],
		disabled_sign_in_methods: [],
		appearance: { theme: "light", accent: "azure" },
		hide_library_items: false,
		hide_watched_items: true,
		excluded_service_ids: [],
	});
	for (const key of [["config"], ["home"], ["rails"], ["title"]]) {
		expect(queryClient.getQueryState(key)?.isInvalidated ?? true).toBe(true);
	}
	expect(screen.queryByLabelText(/key|token|url|secret/i)).toBeNull();
});

test.each([false, true])(
	"sign-in methods respect configuration and lock: %s",
	async (locked) => {
		const base = routeAdminFetch();
		const fetchMock = vi.fn(
			async (input: RequestInfo | URL, init?: RequestInit) => {
				if (String(input) === "/api/v1/settings" && !init?.method)
					return response({
						...SETTINGS,
						configured_sign_in_methods: ["plex", "jellyfin"],
						locked_fields: locked ? ["disabled_sign_in_methods"] : [],
						settings: {
							...SETTINGS.settings,
							disabled_sign_in_methods: ["plex"],
						},
						sign_in_link_counts: [
							{ methods: ["plex"], count: 2 },
							{ methods: ["jellyfin"], count: 1 },
							{ methods: ["plex", "jellyfin"], count: 3 },
							{ methods: [], count: 1 },
						],
					});
				return base(input, init);
			},
		);
		renderSettings(fetchMock);
		const plex = await screen.findByRole("checkbox", { name: "Plex" });
		const jellyfin = screen.getByRole("checkbox", { name: "Jellyfin" });
		expect(
			(
				screen.getByRole("checkbox", {
					name: "Seerr (Not configured)",
				}) as HTMLInputElement
			).disabled,
		).toBe(true);
		expect((jellyfin as HTMLInputElement).checked).toBe(true);
		expect((jellyfin as HTMLInputElement).disabled).toBe(true);
		expect((plex as HTMLInputElement).disabled).toBe(locked);
		expect(screen.getByText(/3 members would have no way/)).toBeTruthy();
		if (locked) {
			expect(
				screen.getByText(/controlled by TASTERR_SIGN_IN_METHODS/),
			).toBeTruthy();
		} else {
			fireEvent.click(plex);
			expect(screen.getByText(/1 member would have no way/)).toBeTruthy();
			fireEvent.click(jellyfin);
			expect((plex as HTMLInputElement).disabled).toBe(true);
			expect(screen.getByText(/2 members would have no way/)).toBeTruthy();
			fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
			await screen.findByText("Settings saved.");
			const put = fetchMock.mock.calls.find(
				([, init]) => init?.method === "PUT",
			);
			expect(
				JSON.parse(String(put?.[1]?.body)).disabled_sign_in_methods,
			).toEqual(["jellyfin"]);
		}
	},
);

test("changing region clears selections and loads region services", async () => {
	const fetchMock = routeAdminFetch();
	renderSettings(fetchMock);
	await screen.findByLabelText("Netflix");
	fireEvent.change(screen.getByLabelText("Region"), {
		target: { value: "GB" },
	});
	await waitFor(() =>
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/v1/services?region=GB",
			undefined,
		),
	);
	expect(screen.queryByText(/Selected:/)).toBeNull();
});

test("labels metadata languages, retains a saved code missing from options, and saves the selection", async () => {
	const baseFetch = routeAdminFetch();
	const fetchMock = vi.fn(
		async (input: RequestInfo | URL, init?: RequestInit) => {
			if (String(input) === "/api/v1/settings" && !init?.method) {
				return response({
					...SETTINGS,
					settings: { ...SETTINGS.settings, language: "fr-CA" },
				});
			}
			return baseFetch(input, init);
		},
	);
	renderSettings(fetchMock);
	const select = (await screen.findByLabelText(
		"Metadata language",
	)) as HTMLSelectElement;
	const names = new Intl.DisplayNames(undefined, { type: "language" });
	expect(select.value).toBe("fr-CA");
	expect(
		await screen.findByRole("option", { name: `${names.of("es-ES")} (es-ES)` }),
	).toBeTruthy();
	expect(
		screen.getByRole("option", { name: `${names.of("fr-CA")} (fr-CA)` }),
	).toBeTruthy();
	fireEvent.change(select, { target: { value: "es-ES" } });
	expect(
		screen.getByRole("option", { name: `${names.of("fr-CA")} (fr-CA)` }),
	).toBeTruthy();
	fireEvent.change(select, { target: { value: "fr-CA" } });
	expect(select.value).toBe("fr-CA");
	expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
		false,
	);
	fireEvent.change(select, { target: { value: "es-ES" } });
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(put?.[1]?.body)).language).toBe("es-ES");
});

test("keeps the saved metadata language selectable when choices fail", async () => {
	const baseFetch = routeAdminFetch();
	renderSettings(
		vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
			String(input) === "/api/v1/languages"
				? response({}, 503)
				: baseFetch(input, init),
		),
	);
	const select = (await screen.findByLabelText(
		"Metadata language",
	)) as HTMLSelectElement;
	expect(select.value).toBe("en-US");
	expect(
		await screen.findByText(/Language options are unavailable/),
	).toBeTruthy();
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
});

test("saves exclusions separately from selected services and clears them on region change", async () => {
	const fetchMock = routeAdminFetch();
	renderSettings(fetchMock);
	await screen.findByLabelText("Exclude Netflix");
	fireEvent.click(screen.getByLabelText("Hide titles already in the library"));
	fireEvent.click(screen.getByLabelText("Exclude Netflix"));
	expect((screen.getByLabelText("Netflix") as HTMLInputElement).checked).toBe(
		true,
	);
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
		service_ids: [8],
		hide_library_items: true,
		excluded_service_ids: [8],
	});
	fireEvent.change(screen.getByLabelText("Region"), {
		target: { value: "GB" },
	});
	await waitFor(() =>
		expect(
			(screen.getByLabelText("Exclude Netflix") as HTMLInputElement).checked,
		).toBe(false),
	);
});

test.each([false, true])(
	"watched hiding renders its effective value and lock=%s",
	async (locked) => {
		const baseFetch = routeAdminFetch();
		const fetchMock = vi.fn(
			async (input: RequestInfo | URL, init?: RequestInit) => {
				if (String(input) === "/api/v1/settings" && !init?.method) {
					return response({
						...SETTINGS,
						settings: { ...SETTINGS.settings, hide_watched_items: !locked },
						locked_fields: locked ? ["hide_watched_items"] : [],
					});
				}
				return baseFetch(input, init);
			},
		);
		renderSettings(fetchMock);
		const checkbox = (await screen.findByLabelText(
			"Hide titles members have watched",
		)) as HTMLInputElement;
		expect(checkbox.checked).toBe(!locked);
		expect(checkbox.disabled).toBe(locked);
		expect(screen.getByText(/Each member's own watched titles/)).toBeTruthy();
		expect(screen.getByText(/Not interested always hides/)).toBeTruthy();
		expect(screen.getByText(/Unknown availability stays visible/)).toBeTruthy();
		if (locked) {
			expect(
				screen.getByText(
					"Watched-title hiding is controlled by an environment variable.",
				),
			).toBeTruthy();
		} else {
			fireEvent.click(checkbox);
			expect(checkbox.checked).toBe(false);
		}
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await screen.findByText("Settings saved.");
		const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
		expect(JSON.parse(String(put?.[1]?.body)).hide_watched_items).toBe(false);
	},
);

test("shows environment locks and preserves locked exclusions when changing region", async () => {
	const excludedIds = [8, 99, 100, 101, 102, 103, 104, 105];
	const baseFetch = routeAdminFetch();
	const fetchMock = vi.fn(
		async (input: RequestInfo | URL, init?: RequestInit) => {
			if (String(input) === "/api/v1/settings" && !init?.method)
				return response({
					...SETTINGS,
					settings: {
						...SETTINGS.settings,
						hide_library_items: true,
						excluded_service_ids: excludedIds,
					},
					locked_fields: ["hide_library_items", "excluded_service_ids"],
				});
			return baseFetch(input, init);
		},
	);
	renderSettings(fetchMock);
	await screen.findByLabelText("Exclude Netflix");
	expect(screen.queryByText(/Exclusion limit reached/)).toBeNull();
	expect(
		(
			screen.getByLabelText(
				"Hide titles already in the library",
			) as HTMLInputElement
		).disabled,
	).toBe(true);
	expect(
		(
			screen
				.getByLabelText("Exclude Netflix")
				.closest("fieldset") as HTMLFieldSetElement
		).disabled,
	).toBe(true);
	expect(
		screen.getByText(
			"Service exclusions are controlled by an environment variable.",
		),
	).toBeTruthy();
	fireEvent.change(screen.getByLabelText("Region"), {
		target: { value: "GB" },
	});
	await screen.findByLabelText("Exclude Netflix");
	expect(
		(screen.getByLabelText("Exclude Netflix") as HTMLInputElement).checked,
	).toBe(true);
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(put?.[1]?.body))).toMatchObject({
		region: "GB",
		excluded_service_ids: excludedIds,
	});
});

test("missing excluded services stay removable at the eight-service limit", async () => {
	const missingIds = Array.from({ length: 8 }, (_, index) => 99 + index);
	const baseFetch = routeAdminFetch();
	const fetchMock = vi.fn(
		async (input: RequestInfo | URL, init?: RequestInit) => {
			if (String(input) === "/api/v1/settings" && !init?.method)
				return response({
					...SETTINGS,
					settings: { ...SETTINGS.settings, excluded_service_ids: missingIds },
				});
			return baseFetch(input, init);
		},
	);
	renderSettings(fetchMock);
	await screen.findByLabelText("Exclude Netflix");
	expect(screen.getByText(/Exclusion limit reached/)).toBeTruthy();
	expect(
		(screen.getByLabelText("Exclude Netflix") as HTMLInputElement).disabled,
	).toBe(true);
	fireEvent.click(
		screen.getByLabelText("Exclude Service 99 (not in current options)"),
	);
	expect(screen.queryByText(/Exclusion limit reached/)).toBeNull();
	expect(
		(screen.getByLabelText("Exclude Netflix") as HTMLInputElement).disabled,
	).toBe(false);
	fireEvent.click(screen.getByLabelText("Exclude Netflix"));
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	const put = fetchMock.mock.calls.find(([, init]) => init?.method === "PUT");
	expect(JSON.parse(String(put?.[1]?.body)).excluded_service_ids).toEqual([
		...missingIds.slice(1),
		8,
	]);
});

test("saved exclusion labels wait for regional options without losing the selection", async () => {
	const options = deferred<Response>();
	const baseFetch = routeAdminFetch();
	const fetchMock = vi.fn(
		async (input: RequestInfo | URL, init?: RequestInit) => {
			if (String(input) === "/api/v1/settings" && !init?.method)
				return response({
					...SETTINGS,
					settings: { ...SETTINGS.settings, excluded_service_ids: [8] },
				});
			if (String(input).includes("/api/v1/services")) return options.promise;
			return baseFetch(input, init);
		},
	);
	renderSettings(fetchMock);
	expect(
		(
			(await screen.findByLabelText(
				"Exclude Service 8 (loading options…)",
			)) as HTMLInputElement
		).checked,
	).toBe(true);
	expect(
		screen.queryByLabelText("Exclude Service 8 (not in current options)"),
	).toBeNull();
	options.resolve(response(SERVICES));
	expect(
		((await screen.findByLabelText("Exclude Netflix")) as HTMLInputElement)
			.checked,
	).toBe(true);
});

test.each([false, true])(
	"missing exclusions remain visible when options fail and honor locks=%s",
	async (locked) => {
		const baseFetch = routeAdminFetch();
		const fetchMock = vi.fn(
			async (input: RequestInfo | URL, init?: RequestInit) => {
				if (String(input) === "/api/v1/settings" && !init?.method)
					return response({
						...SETTINGS,
						settings: {
							...SETTINGS.settings,
							excluded_service_ids: Array.from(
								{ length: 8 },
								(_, index) => 99 + index,
							),
						},
						locked_fields: locked ? ["excluded_service_ids"] : [],
					});
				if (String(input).includes("/api/v1/services"))
					return response({}, 502);
				return baseFetch(input, init);
			},
		);
		renderSettings(fetchMock);
		const checkbox = await screen.findByLabelText(
			"Exclude Service 99 (options unavailable)",
		);
		await screen.findByText(/Exclusion services are unavailable/);
		expect((checkbox as HTMLInputElement).checked).toBe(true);
		expect((checkbox.closest("fieldset") as HTMLFieldSetElement).disabled).toBe(
			locked,
		);
		expect(Boolean(screen.queryByText(/Exclusion limit reached/))).toBe(
			!locked,
		);
		if (!locked) {
			fireEvent.click(checkbox);
			expect((checkbox as HTMLInputElement).checked).toBe(false);
			expect(screen.queryByText(/Exclusion limit reached/)).toBeNull();
		}
	},
);

test("connection results are announced without exposing configuration", async () => {
	const fetchMock = routeAdminFetch();
	renderSettings(fetchMock);
	await screen.findByRole("heading", { name: "Settings" });
	await screen.findByLabelText("Netflix");
	fireEvent.click(screen.getByRole("button", { name: "Test TMDB" }));
	const result = await screen.findByText("TMDB: Connection successful");
	expect(result.tagName).toBe("OUTPUT");
	const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
	expect(JSON.parse(String(post?.[1]?.body))).toEqual({ target: "tmdb" });
});

const SAVED_ROUTE = "a".repeat(64);
const OTHER_ROUTE = "b".repeat(64);
const PLEX_TEST = {
	target: "plex",
	ok: true,
	detail: "Connection successful",
	plex_status: { health: "working", last_success_ms: 21 },
	plex_routes: [
		{ label: "Server 1, Local 1", route_id: SAVED_ROUTE, latency_ms: 21 },
		{ label: "Server 1, Local 2", route_id: OTHER_ROUTE, latency_ms: 42 },
		{ label: "Server 1, Relay 1", route_id: null, latency_ms: null },
	],
};

function plexFetch({
	route = null as string | null,
	locked = false,
	status = { health: "untested", last_success_ms: null } as {
		health: string;
		last_success_ms: number | null;
	},
	runTest = async () => response(PLEX_TEST),
	save = undefined as (() => Promise<Response>) | undefined,
	load = undefined as (() => Promise<Response>) | undefined,
} = {}) {
	const base = routeAdminFetch();
	let current = {
		...SETTINGS,
		settings: { ...SETTINGS.settings, plex_route: route },
		locked_fields: locked ? ["plex_route"] : [],
		plex_status: status,
	};
	return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
		const url = String(input);
		if (url === "/api/v1/connection-test") return runTest();
		if (url !== "/api/v1/settings") return base(input, init);
		if (init?.method === "PUT") {
			if (save) return save();
			// Omitted routes keep the stored one, as the backend does.
			current = {
				...current,
				settings: {
					...current.settings,
					...JSON.parse(String(init.body)),
				},
			};
		} else if (load) return load();
		return response(current);
	});
}

function savedBody(fetchMock: ReturnType<typeof vi.fn>) {
	const puts = fetchMock.mock.calls.filter(
		([, init]) => init?.method === "PUT",
	);
	return JSON.parse(String(puts.at(-1)?.[1]?.body));
}

async function testPlex() {
	fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
	return screen.findByText("Server 1, Relay 1: Failed");
}

const resetBox = () =>
	screen.getByRole("checkbox", {
		name: "Reset to Automatic when I save",
	}) as HTMLInputElement;
const routeRadio = (name: string) =>
	screen.getByRole("radio", { name }) as HTMLInputElement;

test("Plex routes are chosen from verified results and stored only on save", async () => {
	const fetchMock = plexFetch({ route: SAVED_ROUTE });
	renderSettings(fetchMock);
	const failed = await testPlex();
	expect(failed.closest("li")?.querySelector("input, button")).toBeNull();
	expect(screen.getAllByRole("button", { name: /^Copy ID/ })).toHaveLength(2);
	expect(routeRadio("Server 1, Local 1: 21 ms").checked).toBe(true);

	const other = routeRadio("Server 1, Local 2: 42 ms");
	other.focus();
	expect(document.activeElement).toBe(other);
	fireEvent.click(other);
	expect(other.checked).toBe(true);
	expect(screen.getByText(/^Save settings to use the selected/)).toBeTruthy();
	expect(fetchMock.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(
		false,
	);

	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	expect(savedBody(fetchMock).plex_route).toBe(OTHER_ROUTE);
	expect(screen.queryByText(/^Save settings to use the selected/)).toBeNull();

	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await waitFor(() =>
		expect(
			fetchMock.mock.calls.filter(([, init]) => init?.method === "PUT"),
		).toHaveLength(2),
	);
	expect(savedBody(fetchMock)).not.toHaveProperty("plex_route");
});

test.each([null, SAVED_ROUTE])(
	"unrelated saves omit the route and an explicit reset sends null: %s",
	async (route) => {
		const fetchMock = plexFetch({ route });
		renderSettings(fetchMock);
		fireEvent.click(await screen.findByLabelText("light"));
		fireEvent.click(resetBox());
		expect(resetBox().checked).toBe(true);
		fireEvent.click(resetBox());
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await screen.findByText("Settings saved.");
		expect(savedBody(fetchMock)).not.toHaveProperty("plex_route");

		fireEvent.click(resetBox());
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await waitFor(() => expect(savedBody(fetchMock).plex_route).toBeNull());
		await waitFor(() => expect(resetBox().checked).toBe(false));
		expect(screen.getByText("Source: Automatic")).toBeTruthy();
	},
);

test("a Plex test refreshes status and keeps unsaved edits", async () => {
	const fetchMock = plexFetch({ route: SAVED_ROUTE });
	const queryClient = renderSettings(fetchMock);
	fireEvent.click(await screen.findByLabelText("light"));
	expect(screen.getByText("Health: Untested")).toBeTruthy();
	expect(screen.queryByText(/Last successful identity check/)).toBeNull();

	await testPlex();
	expect(await screen.findByText("Health: Working")).toBeTruthy();
	expect(
		screen.getByText("Last successful identity check: 21 ms"),
	).toBeTruthy();
	fireEvent.click(routeRadio("Server 1, Local 2: 42 ms"));

	await queryClient.refetchQueries({ queryKey: ["admin", "settings"] });
	expect(await screen.findByText("Health: Untested")).toBeTruthy();
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
	expect(routeRadio("Server 1, Local 2: 42 ms").checked).toBe(true);
});

test("an explicit reset during a Plex test discards its status", async () => {
	const lateTest = deferred<Response>();
	const fetchMock = plexFetch({ runTest: () => lateTest.promise });
	renderSettings(fetchMock);
	fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
	fireEvent.click(resetBox());
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	lateTest.resolve(response(PLEX_TEST));
	await screen.findByText("Server 1, Relay 1: Failed");
	expect(screen.getByText("Health: Untested")).toBeTruthy();
});

test("a new route saved during a Plex test discards its status", async () => {
	const lateTest = deferred<Response>();
	const runTest = vi
		.fn(() => lateTest.promise)
		.mockResolvedValueOnce(response(PLEX_TEST));
	renderSettings(plexFetch({ route: SAVED_ROUTE, runTest }));
	await testPlex();
	fireEvent.click(routeRadio("Server 1, Local 2: 42 ms"));
	fireEvent.click(screen.getByRole("button", { name: "Test Plex" }));
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	lateTest.resolve(response(PLEX_TEST));
	await screen.findByText("Server 1, Relay 1: Failed");
	expect(screen.getByText("Health: Untested")).toBeTruthy();
});

test("an unrelated save during a Plex test keeps the test status", async () => {
	const lateTest = deferred<Response>();
	const fetchMock = plexFetch({
		route: SAVED_ROUTE,
		runTest: () => lateTest.promise,
	});
	renderSettings(fetchMock);
	fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
	const region = screen.getByLabelText("Region") as HTMLSelectElement;
	fireEvent.change(region, { target: { value: "GB" } });
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	expect(savedBody(fetchMock)).not.toHaveProperty("plex_route");
	fireEvent.click(screen.getByLabelText("light"));

	lateTest.resolve(response(PLEX_TEST));
	expect(await screen.findByText("Health: Working")).toBeTruthy();
	expect(
		screen.getByText("Last successful identity check: 21 ms"),
	).toBeTruthy();
	expect(region.value).toBe("GB");
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
});

test.each([
	{ name: "an unrelated save", stored: SAVED_ROUTE, health: "Working" },
	{ name: "a reset", reset: true, stored: null, health: "Untested" },
	{
		name: "a route changed in another tab",
		stored: OTHER_ROUTE,
		health: "Untested",
	},
])(
	"a Plex test finishing before $name responds leaves health $health",
	async ({ reset, stored, health }) => {
		const lateTest = deferred<Response>();
		const lateSave = deferred<Response>();
		renderSettings(
			plexFetch({
				route: SAVED_ROUTE,
				runTest: () => lateTest.promise,
				save: () => lateSave.promise,
			}),
		);
		fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
		if (reset) fireEvent.click(resetBox());
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await screen.findByRole("button", { name: "Saving…" });
		lateTest.resolve(response(PLEX_TEST));
		await screen.findByText("Health: Working");

		lateSave.resolve(
			response({
				...SETTINGS,
				settings: { ...SETTINGS.settings, plex_route: stored },
				locked_fields: [],
				plex_status: { health: "untested", last_success_ms: null },
			}),
		);
		await screen.findByText("Settings saved.");
		expect(screen.getByText(`Health: ${health}`)).toBeTruthy();
	},
);

const settingsBody = (
	plex_status: { health: string; last_success_ms: number | null } = {
		health: "untested",
		last_success_ms: null,
	},
) => ({
	...SETTINGS,
	settings: { ...SETTINGS.settings, plex_route: SAVED_ROUTE },
	locked_fields: [],
	plex_status,
});

async function renderWithPendingRead() {
	const staleRead = deferred<Response>();
	const load = vi
		.fn(async () =>
			response(settingsBody({ health: "working", last_success_ms: 33 })),
		)
		.mockResolvedValueOnce(response(settingsBody()))
		.mockReturnValueOnce(staleRead.promise);
	const queryClient = renderSettings(plexFetch({ route: SAVED_ROUTE, load }));
	await screen.findByRole("heading", { name: "Settings" });
	const refetch = queryClient.refetchQueries({
		queryKey: ["admin", "settings"],
	});
	await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
	const finishStaleRead = () =>
		act(async () => {
			staleRead.resolve(response(settingsBody()));
			await refetch;
			// TanStack Query notifies React on the next timer tick.
			await new Promise((done) => setTimeout(done));
		});
	return { load, finishStaleRead };
}

test("a settings read pending before a Plex test is replaced, not published", async () => {
	const { load, finishStaleRead } = await renderWithPendingRead();
	fireEvent.click(screen.getByLabelText("light"));
	await testPlex();
	await finishStaleRead();
	expect(
		await screen.findByText("Last successful identity check: 33 ms"),
	).toBeTruthy();
	expect(screen.getByText("Health: Working")).toBeTruthy();
	expect(load).toHaveBeenCalledTimes(3);
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
});

test.each([
	{ name: "save", reset: false, source: "Saved" },
	{ name: "reset", reset: true, source: "Automatic" },
])(
	"a settings read pending before a $name cannot overwrite it",
	async ({ reset, source }) => {
		const { finishStaleRead } = await renderWithPendingRead();
		fireEvent.click(screen.getByLabelText("light"));
		if (reset) fireEvent.click(resetBox());
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await screen.findByText("Settings saved.");
		await finishStaleRead();
		expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
			true,
		);
		expect(screen.getByText(`Source: ${source}`)).toBeTruthy();
	},
);

test.each(["session change", "reset", "route change in another tab"])(
	"a %s while a Plex test cancels reads discards its status",
	async (change) => {
		const queryKey = ["admin", "settings"];
		const cancellation = deferred<void>();
		const queryClient = renderSettings(plexFetch({ route: SAVED_ROUTE }));
		await screen.findByRole("heading", { name: "Settings" });
		const cancelQueries = vi
			.spyOn(queryClient, "cancelQueries")
			.mockImplementationOnce(() => cancellation.promise);
		fireEvent.click(screen.getByRole("button", { name: "Test Plex" }));
		await waitFor(() => expect(cancelQueries).toHaveBeenCalledOnce());
		if (change === "reset") {
			fireEvent.click(resetBox());
			fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
			await screen.findByText("Settings saved.");
		} else if (change === "session change") {
			await act(() => setConfirmedSession(queryClient, null));
			queryClient.setQueryData(queryKey, settingsBody());
		} else {
			act(() => {
				queryClient.setQueryData(queryKey, routeBody(OTHER_ROUTE));
			});
		}
		await act(async () => cancellation.resolve());
		expect(queryClient.getQueryData(queryKey)).toMatchObject({
			plex_status: { health: "untested" },
		});
	},
);

const timed = (last_success_ms: number) => ({
	health: "working",
	last_success_ms,
});
const routeBody = (
	plex_route: string | null,
	plex_status?: ReturnType<typeof timed>,
) => {
	const body = settingsBody(plex_status);
	return { ...body, settings: { ...body.settings, plex_route } };
};
const lateTestBody = { ...PLEX_TEST, plex_status: timed(55) };

/** Resolves a settings read, then lets TanStack Query notify React. */
const finishRead = (read: { resolve: (value: Response) => void }, body = {}) =>
	act(async () => {
		read.resolve(response(body));
		// The first tick settles the read. The second runs after its notification.
		await new Promise((done) => setTimeout(done));
		await new Promise((done) => setTimeout(done));
	});

/** Answers the first settings read, then leaves each later one pending. */
function pendingReads(first: object) {
	const reads: ReturnType<typeof deferred<Response>>[] = [];
	const load = vi
		.fn(() => {
			const read = deferred<Response>();
			reads.push(read);
			return read.promise;
		})
		.mockResolvedValueOnce(response(first));
	const nextRead = async (count: number) => {
		await waitFor(() => expect(reads).toHaveLength(count));
		return reads[count - 1];
	};
	return { load, reads, nextRead };
}

test("a route another tab changed during a Plex test shows the server's status", async () => {
	const lateTest = deferred<Response>();
	const { load, nextRead } = pendingReads(routeBody(SAVED_ROUTE, timed(21)));
	const queryClient = renderSettings(
		plexFetch({ load, runTest: () => lateTest.promise }),
	);
	fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
	void queryClient.refetchQueries({ queryKey: ["admin", "settings"] });
	await finishRead(await nextRead(1), routeBody(OTHER_ROUTE));
	expect(screen.getByText("Health: Untested")).toBeTruthy();
	fireEvent.click(screen.getByLabelText("light"));

	lateTest.resolve(response(lateTestBody));
	await screen.findByText("Server 1, Relay 1: Failed");
	expect(screen.getByText("Health: Untested")).toBeTruthy();
	await finishRead(await nextRead(2), routeBody(OTHER_ROUTE, timed(99)));
	expect(
		screen.getByText("Last successful identity check: 99 ms"),
	).toBeTruthy();
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
});

test.each(["the Plex test", "the status re-read"])(
	"a stale settings read started during %s cannot restore the old status",
	async (phase) => {
		const lateTest = deferred<Response>();
		const old = routeBody(SAVED_ROUTE, timed(21));
		const updated = routeBody(SAVED_ROUTE, timed(55));
		const { load, reads, nextRead } = pendingReads(old);
		const queryClient = renderSettings(
			plexFetch({
				load,
				save: async () => response(old),
				runTest: vi
					.fn(() => lateTest.promise)
					.mockResolvedValueOnce(response(PLEX_TEST)),
			}),
		);
		const focusRead = (count: number) => {
			void queryClient.refetchQueries({ queryKey: ["admin", "settings"] });
			return nextRead(count);
		};
		await testPlex();
		// Choosing the stored route again submits it, so the save supersedes the test.
		fireEvent.click(routeRadio("Server 1, Local 2: 42 ms"));
		fireEvent.click(routeRadio("Server 1, Local 1: 21 ms"));
		fireEvent.click(screen.getByRole("button", { name: "Test Plex" }));
		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await screen.findByText("Settings saved.");
		fireEvent.click(screen.getByLabelText("light"));

		let stale: (typeof reads)[number];
		if (phase === "the Plex test") {
			stale = await focusRead(1);
			lateTest.resolve(response(lateTestBody));
			await finishRead(await nextRead(2), updated);
		} else {
			lateTest.resolve(response(lateTestBody));
			const reread = await nextRead(1);
			stale = await focusRead(2);
			await finishRead(reread, updated);
			await finishRead(await nextRead(3), updated);
		}
		await finishRead(stale, old);
		expect(
			screen.getByText("Last successful identity check: 55 ms"),
		).toBeTruthy();
		expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
			true,
		);
	},
);

/** Saves the already stored route while a second Plex test is running. */
async function resaveRouteDuringTest({
	testFirst = false,
	saved = routeBody(SAVED_ROUTE, timed(21)),
} = {}) {
	const lateTest = deferred<Response>();
	const lateSave = deferred<Response>();
	const reread = deferred<Response>();
	const load = vi
		.fn(() => reread.promise)
		.mockResolvedValueOnce(response(routeBody(SAVED_ROUTE)));
	const fetchMock = plexFetch({
		load,
		save: () => lateSave.promise,
		runTest: vi
			.fn(() => lateTest.promise)
			.mockResolvedValueOnce(response(PLEX_TEST)),
	});
	renderSettings(fetchMock);
	await testPlex();
	fireEvent.click(routeRadio("Server 1, Local 2: 42 ms"));
	fireEvent.click(routeRadio("Server 1, Local 1: 21 ms"));
	fireEvent.click(screen.getByRole("button", { name: "Test Plex" }));
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByRole("button", { name: "Saving…" });
	expect(savedBody(fetchMock).plex_route).toBe(SAVED_ROUTE);
	if (testFirst) {
		lateTest.resolve(response(lateTestBody));
		await screen.findByText("Last successful identity check: 55 ms");
	}
	lateSave.resolve(response(saved));
	await screen.findByText("Settings saved.");
	fireEvent.click(screen.getByLabelText("light"));
	if (!testFirst) {
		lateTest.resolve(response(lateTestBody));
		await screen.findByText("Server 1, Relay 1: Failed");
	}
	await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
	expect(
		screen.queryByText("Last successful identity check: 55 ms"),
	).toBeNull();
	return reread;
}

test.each([
	{ order: "after", testFirst: false },
	{ order: "before", testFirst: true },
])(
	"a Plex test finishing $order the same route is resaved shows the server's status",
	async ({ testFirst }) => {
		const reread = await resaveRouteDuringTest({ testFirst });
		await finishRead(reread, routeBody(SAVED_ROUTE, timed(55)));
		expect(
			screen.getByText("Last successful identity check: 55 ms"),
		).toBeTruthy();
		expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
			true,
		);
	},
);

test("resaving a route another tab had changed keeps the cleared status", async () => {
	const reread = await resaveRouteDuringTest({ saved: routeBody(SAVED_ROUTE) });
	await finishRead(reread, routeBody(SAVED_ROUTE));
	expect(screen.getByText("Health: Untested")).toBeTruthy();
	expect(screen.queryByText(/Last successful identity check/)).toBeNull();
});

test("a status re-read ignores another tab's newer route and keeps edits", async () => {
	const reread = await resaveRouteDuringTest();
	const changed = routeBody(OTHER_ROUTE, timed(99));
	changed.settings.region = "GB";
	await finishRead(reread, changed);
	expect(
		screen.getByText("Last successful identity check: 21 ms"),
	).toBeTruthy();
	expect((screen.getByLabelText("Region") as HTMLSelectElement).value).toBe(
		"US",
	);
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
});

test.each(["reset", "session change"])(
	"a %s discards a pending status re-read, even when already Automatic",
	async (change) => {
		const lateTest = deferred<Response>();
		const reread = deferred<Response>();
		const load = vi
			.fn(() => reread.promise)
			.mockResolvedValueOnce(response(routeBody(null)));
		const fetchMock = plexFetch({ load, runTest: () => lateTest.promise });
		const queryClient = renderSettings(fetchMock);
		const reset = async () => {
			fireEvent.click(resetBox());
			fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
			await screen.findByText("Settings saved.");
		};
		fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
		await reset();
		lateTest.resolve(response(lateTestBody));
		await waitFor(() => expect(load).toHaveBeenCalledTimes(2));

		const queryKey = ["admin", "settings"];
		if (change === "reset") await reset();
		else {
			await act(() => setConfirmedSession(queryClient, null));
			queryClient.setQueryData(queryKey, routeBody(null));
		}
		await finishRead(reread, routeBody(null, timed(55)));
		expect(queryClient.getQueryData(queryKey)).toMatchObject({
			plex_status: { health: "untested" },
		});
	},
);

test.each([
	["working", "Working"],
	["fallback", "Fallback (using another connection)"],
	["unavailable", "Unavailable"],
])(
	"Plex status shows %s health with the last success",
	async (health, text) => {
		renderSettings(
			plexFetch({ route: SAVED_ROUTE, status: { health, last_success_ms: 0 } }),
		);
		expect(await screen.findByText(`Health: ${text}`)).toBeTruthy();
		expect(screen.getByText("Source: Saved")).toBeTruthy();
		expect(
			screen.getByText("Last successful identity check: 0 ms"),
		).toBeTruthy();
	},
);

test("an inconclusive Plex test keeps the previous status", async () => {
	renderSettings(
		plexFetch({
			status: { health: "working", last_success_ms: 12 },
			runTest: async () =>
				response({
					target: "plex",
					ok: false,
					detail: "Connection failed",
					plex_status: null,
					plex_routes: [],
				}),
		}),
	);
	fireEvent.click(await screen.findByRole("button", { name: "Test Plex" }));
	expect((await screen.findByText("Plex: Connection failed")).role).toBe(
		"alert",
	);
	expect(screen.getByText("Health: Working")).toBeTruthy();
	expect(
		screen.getByText("Last successful identity check: 12 ms"),
	).toBeTruthy();
});

test("an environment route locks selection but not testing or copying", async () => {
	const writeText = vi.fn(() => Promise.resolve());
	vi.stubGlobal("navigator", { clipboard: { writeText } });
	const fetchMock = plexFetch({ route: SAVED_ROUTE, locked: true });
	renderSettings(fetchMock);
	expect(await screen.findByText("Source: Environment")).toBeTruthy();
	expect(screen.getByText(/controlled by TASTERR_PLEX_ROUTE/)).toBeTruthy();
	await testPlex();
	expect(routeRadio("Server 1, Local 1: 21 ms").checked).toBe(true);
	expect(routeRadio("Server 1, Local 2: 42 ms").disabled).toBe(true);
	expect(resetBox().disabled).toBe(true);

	fireEvent.click(
		screen.getByRole("button", { name: "Copy ID for Server 1, Local 2" }),
	);
	expect(await screen.findByText("Route ID copied.")).toBeTruthy();
	expect(writeText).toHaveBeenCalledWith(OTHER_ROUTE);
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	await screen.findByText("Settings saved.");
	expect(savedBody(fetchMock)).not.toHaveProperty("plex_route");
});

test("a failed copy offers the route ID as selectable text", async () => {
	vi.stubGlobal("navigator", {
		clipboard: { writeText: vi.fn(() => Promise.reject(new Error("denied"))) },
	});
	renderSettings(plexFetch());
	await testPlex();
	fireEvent.click(
		screen.getByRole("button", { name: "Copy ID for Server 1, Local 1" }),
	);
	expect((await screen.findByText(/Could not copy the route ID/)).role).toBe(
		"alert",
	);
	const text = screen.getByRole("textbox", {
		name: "Route ID for Server 1, Local 1",
	}) as HTMLTextAreaElement;
	text.focus();
	expect(text.value).toBe(SAVED_ROUTE);
	expect(text.readOnly).toBe(true);
	expect([text.selectionStart, text.selectionEnd]).toEqual([0, 64]);
});

test("a refused reset reports the error and keeps the draft", async () => {
	const fetchMock = plexFetch({
		route: SAVED_ROUTE,
		save: async () => response({ detail: "Plex route is locked" }, 409),
	});
	renderSettings(fetchMock);
	fireEvent.click(await screen.findByLabelText("light"));
	fireEvent.click(resetBox());
	fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
	expect(await screen.findByText("Plex route is locked")).toBeTruthy();
	expect(savedBody(fetchMock).plex_route).toBeNull();
	expect(resetBox().checked).toBe(true);
	expect((screen.getByLabelText("light") as HTMLInputElement).checked).toBe(
		true,
	);
});

test.each(["request", "cancellation"])(
	"a late save cannot repopulate cache after the session changes during %s",
	async (phase) => {
		const lateSave = deferred<Response>();
		const cancellation = deferred<void>();
		const baseFetch = routeAdminFetch();
		const fetchMock = vi.fn(
			async (input: RequestInfo | URL, init?: RequestInit) => {
				if (String(input) === "/api/v1/settings" && init?.method === "PUT") {
					return lateSave.promise;
				}
				return baseFetch(input, init);
			},
		);
		const queryClient = new QueryClient({
			defaultOptions: { queries: { retry: false } },
		});
		const cancelQueries = vi.spyOn(queryClient, "cancelQueries");
		if (phase === "cancellation")
			cancelQueries.mockImplementationOnce(() => cancellation.promise);
		queryClient.setQueryData(["auth", "me"], {
			id: 1,
			display_name: "Viewer A",
			avatar_url: null,
			is_admin: true,
		});
		renderSettings(fetchMock, queryClient);
		await screen.findByLabelText("Netflix");

		fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
		await waitFor(() =>
			expect(fetchMock).toHaveBeenCalledWith(
				"/api/v1/settings",
				expect.objectContaining({ method: "PUT" }),
			),
		);
		expect(queryClient.getMutationCache().getAll()).toHaveLength(1);
		if (phase === "cancellation") {
			lateSave.resolve(response({ ...SETTINGS, owner: "A-late" }));
			await waitFor(() => expect(cancelQueries).toHaveBeenCalledTimes(8));
			expect(
				cancelQueries.mock.calls.map(([filters]) => filters?.queryKey),
			).toEqual([
				["config"],
				["home"],
				["rails"],
				["title"],
				["search"],
				["admin", "regions"],
				["admin", "services"],
				["admin", "settings"],
			]);
		}
		await setConfirmedSession(queryClient, {
			id: 2,
			display_name: "Viewer B",
			avatar_url: null,
			is_admin: true,
		});
		expect(queryClient.getMutationCache().getAll()).toEqual([]);

		if (phase === "request")
			lateSave.resolve(response({ ...SETTINGS, owner: "A-late" }));
		else cancellation.resolve();
		await waitFor(() =>
			expect(
				(
					screen.getByRole("button", {
						name: "Save settings",
					}) as HTMLButtonElement
				).disabled,
			).toBe(false),
		);
		expect(
			queryClient.getQueryData<{ owner?: string }>(["admin", "settings"])
				?.owner,
		).toBeUndefined();
		expect(
			queryClient.getQueryData(["discovery-settings-revision"]),
		).toBeUndefined();
	},
);
