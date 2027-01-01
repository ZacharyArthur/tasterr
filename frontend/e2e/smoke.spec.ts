import {
	expect,
	type Locator,
	type Page,
	type Route,
	test,
} from "@playwright/test";

const origin = "http://127.0.0.1:8765";
const winterAnime = "/anime?year=2026&season=winter";

async function signIn(page: Page): Promise<void> {
	await page.goto("/");
	await page.getByRole("button", { name: "Continue with Seerr" }).click();
	await page.getByLabel("Email").fill("viewer@example.invalid");
	await page.getByLabel("Password").fill("placeholder-password");
	await page.getByRole("button", { name: "Sign in", exact: true }).click();
	await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

/** Serve synthetic posters, block every other external origin, and record traffic. */
async function watchTraffic(page: Page) {
	const unexpectedOrigins: string[] = [];
	const posterReferers: (string | undefined)[] = [];
	const mediaRequests: unknown[] = [];
	page.on("request", (request) => {
		if (
			request.url() === `${origin}/api/v1/request` &&
			request.method() === "POST"
		)
			mediaRequests.push(request.postDataJSON());
	});
	await page.route(
		(url) => url.origin !== origin,
		async (route) => {
			const url = new URL(route.request().url());
			if (url.origin !== "https://cdn.myanimelist.net") {
				unexpectedOrigins.push(url.origin);
				await route.abort();
				return;
			}
			posterReferers.push(route.request().headers().referer);
			await route.fulfill({
				contentType: "image/svg+xml",
				body: '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300"/>',
			});
		},
	);
	return { unexpectedOrigins, posterReferers, mediaRequests };
}

async function mockPlexSettings(page: Page) {
	const local = "a".repeat(64);
	const remote = "b".repeat(64);
	const saved: (string | null)[] = [];
	await page.route("**/api/v1/auth/me", (route) =>
		route.fulfill({
			json: { id: 1, display_name: "Admin", avatar_url: null, is_admin: true },
		}),
	);
	await page.route("**/api/v1/home", (route) =>
		route.fulfill({ json: { hero: [], rails: [] } }),
	);
	await page.route("**/api/v1/integrations", (route) =>
		route.fulfill({
			json: {
				plex_server_pinned: false,
				jellyfin_configured: false,
				seerr: {
					configured: true,
					media_server: "plex",
					plex: true,
					jellyfin: false,
					local: true,
				},
			},
		}),
	);
	await page.route("**/api/v1/regions", (route) =>
		route.fulfill({
			json: { regions: [{ code: "US", name: "United States" }] },
		}),
	);
	await page.route("**/api/v1/settings", (route) => {
		const request = route.request();
		if (request.method() === "PUT")
			saved.push(request.postDataJSON().plex_route);
		return route.fulfill({
			json: {
				configured_sign_in_methods: ["plex"],
				sign_in_link_counts: [],
				rail_types: [],
				plex_status: { health: "untested", last_success_ms: null },
				settings: {
					region: "US",
					language: "en-US",
					service_ids: [],
					disabled_rail_types: [],
					plex_route: saved.length ? saved.at(-1) : local,
				},
			},
		});
	});
	await page.route("**/api/v1/connection-test", (route) =>
		route.fulfill({
			json: {
				target: "plex",
				ok: true,
				detail: "Connection successful",
				plex_status: { health: "working", last_success_ms: 20 },
				plex_routes: [
					{ label: "Server 1, Local 1", route_id: local, latency_ms: 20 },
					{ label: "Server 1, Remote 1", route_id: remote, latency_ms: 35 },
				],
			},
		}),
	);
	return { saved, remote };
}

/** Report a different deployed entry script to the update check. */
async function fulfillChangedShell(route: Route) {
	const response = await route.fetch();
	const body = (await response.text()).replace(
		/\bindex-[\w-]{8}\.js/,
		"index-old00001.js",
	);
	await route.fulfill({ response, body });
}

function railMovie(id: number) {
	return {
		id,
		media_type: "movie",
		title: `Rail Movie ${id}`,
		overview: "",
		poster_path: null,
		backdrop_path: null,
		year: 2026,
		vote_average: 7,
	};
}

for (const width of [390, 1280]) {
	test(`untouched signed-in Home at ${width}px reloads once after its rails paint`, async ({
		page,
	}) => {
		await page.setViewportSize({ width, height: 844 });
		await mockPlexSettings(page);
		const items = Array.from({ length: 20 }, (_, index) =>
			railMovie(index + 1),
		);
		await page.route("**/api/v1/home", (route) =>
			route.fulfill({
				json: {
					hero: [],
					rails: [{ id: "trending", title: "Trending Now", items }],
				},
			}),
		);
		// Playwright evaluations and locators count as user activation, which
		// cancels the automatic reload. Let the page report its own layout.
		await page.addInitScript(() => {
			let frames = 0;
			const check = () => {
				const rail = document.querySelector("[data-rail-scroller]");
				// A layout-driven scroll event fires on the frame after the layout.
				if (rail && rail.scrollWidth > rail.clientWidth && ++frames === 3)
					console.log("rails painted");
				else requestAnimationFrame(check);
			};
			requestAnimationFrame(check);
		});
		const painted = page.waitForEvent("console", {
			predicate: (message) => message.text() === "rails painted",
		});
		let documents = 0;
		let probes = 0;
		page.on("request", (request) => {
			if (request.isNavigationRequest()) documents++;
		});
		await page.route("**/index.html", async (route) => {
			if (++probes > 1) return route.continue();
			await painted;
			await fulfillChangedShell(route);
		});
		await page.goto("/", { waitUntil: "commit" });
		await expect
			.poll(() => ({ documents, probes }))
			.toEqual({ documents: 2, probes: 2 });
		await expect(
			page.getByRole("heading", { name: "Trending Now" }),
		).toBeVisible();
		await expect(page.getByRole("button", { name: "Reload now" })).toHaveCount(
			0,
		);
		expect(documents).toBe(2);
	});
}

test.describe("phone Settings", () => {
	test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

	for (const home of ["once", "always"]) {
		test(`an untouched launch reloads once when old Home is served ${home}`, async ({
			page,
		}) => {
			const upgrade = "/api/_e2e/upgrade?home=";
			let documents = 0;
			let probes = 0;
			page.on("request", (request) => {
				if (request.isNavigationRequest()) documents++;
				if (request.url() === `${origin}/index.html`) probes++;
			});
			try {
				await expect(await page.request.post(upgrade + home)).toBeOK();
				await page.goto("/", { waitUntil: "commit" });
				await expect.poll(() => probes).toBe(2);
				await expect(
					page.getByRole("button", { name: "Continue with Seerr" }),
				).toBeVisible();
				const reload = page.getByRole("button", { name: "Reload now" });
				if (home === "always") {
					await expect(reload).toBeVisible();
				} else {
					await expect(page.locator("script[type=module]")).not.toHaveAttribute(
						"src",
						/old00001/,
					);
					await expect(reload).toHaveCount(0);
				}
				expect(documents).toBe(2);
			} finally {
				await expect(await page.request.post(`${upgrade}current`)).toBeOK();
			}
		});
	}

	const controls = (page: Page) => ({
		testPlex: page.getByRole("button", { name: "Test Plex" }),
		reload: page.getByRole("button", { name: "Reload now" }),
	});

	const topOf = (control: Locator) =>
		control.evaluate((element) => element.getBoundingClientRect().top);

	const unobscured = (control: Locator) =>
		control.evaluate((element) => {
			const { x, y, width, height } = element.getBoundingClientRect();
			return element.contains(
				document.elementFromPoint(x + width / 2, y + height / 2),
			);
		});

	async function expectClearOfBars(control: Locator) {
		expect(
			await control.evaluate((element) => {
				const box = (selector: string) =>
					document.querySelector(selector)?.getBoundingClientRect();
				const { top, bottom } = element.getBoundingClientRect();
				return (
					top >= (box("header")?.bottom ?? Infinity) &&
					bottom <= (box("[data-sticky-actions]")?.top ?? -Infinity)
				);
			}),
		).toBe(true);
		expect(await unobscured(control)).toBe(true);
	}

	async function focusAt(control: Locator, y: number) {
		await control.focus();
		await control.evaluate(
			(element, y) =>
				window.scrollBy(0, element.getBoundingClientRect().top - y),
			y,
		);
		expect(await topOf(control)).toBeCloseTo(y, 0);
		await expectClearOfBars(control);
	}

	const paint = (page: Page) =>
		page.evaluate(
			() =>
				new Promise<void>((resolve) =>
					requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
				),
		);

	async function setVisibility(page: Page, state: DocumentVisibilityState) {
		await page.evaluate((value) => {
			Object.defineProperty(document, "visibilityState", {
				configurable: true,
				value,
			});
			document.dispatchEvent(new Event("visibilitychange"));
		}, state);
		await paint(page);
	}

	/** Open a page on the current build, with an update to offer on return. */
	async function openCurrent(page: Page, path: string) {
		const now = Date.now();
		await page.clock.setFixedTime(now);
		const first = page.waitForResponse(`${origin}/index.html`);
		await page.goto(path);
		await (await first).finished();
		return async () => {
			await setVisibility(page, "hidden");
			await page.route("**/index.html", fulfillChangedShell);
			await page.clock.setFixedTime(now + 61_000);
			await setVisibility(page, "visible");
			// An open dialog hides the notice from role queries.
			await expect(page.locator("[data-update-notice] button")).toBeInViewport({
				ratio: 1,
			});
			await paint(page);
		};
	}

	async function openSettings(page: Page) {
		const { saved } = await mockPlexSettings(page);
		const offerUpdate = await openCurrent(page, "/settings");
		await expect(
			page.getByRole("heading", { name: "Seerr integration" }),
		).toBeVisible();
		await expect(page.getByText("Source: Saved")).toBeVisible();
		return { saved, offerUpdate };
	}

	test("tabbing back with the update notice showing keeps focus below the header", async ({
		page,
	}) => {
		const { offerUpdate } = await openSettings(page);
		await offerUpdate();
		await focusAt(controls(page).testPlex, 148);
		await page.keyboard.press("Shift+Tab");
		const testSeerr = page.getByRole("button", { name: "Test Seerr" });
		await expect(testSeerr).toBeFocused();
		await paint(page);
		await expectClearOfBars(testSeerr);
	});

	test("a resize that wraps the update notice keeps focus above the Save bar", async ({
		page,
	}) => {
		await page.setViewportSize({ width: 373, height: 844 });
		const { offerUpdate } = await openSettings(page);
		await offerUpdate();
		const { testPlex } = controls(page);
		await focusAt(testPlex, 723);
		const headerHeight = () =>
			page.locator("header").evaluate((header) => header.clientHeight);
		const before = await headerHeight();
		await page.setViewportSize({ width: 372, height: 844 });
		await expect.poll(headerHeight).toBeGreaterThan(before);
		await paint(page);
		await expect(testPlex).toBeFocused();
		await expectClearOfBars(testPlex);
	});

	for (const width of [360, 390]) {
		test(`widening from ${width}px keeps focus below the header`, async ({
			page,
		}) => {
			await page.setViewportSize({ width, height: 844 });
			const { offerUpdate } = await openSettings(page);
			await offerUpdate();
			const { testPlex } = controls(page);
			await focusAt(testPlex, 165);
			await page.setViewportSize({ width: 412, height: 844 });
			await paint(page);
			await expect(testPlex).toBeFocused();
			await expectClearOfBars(testPlex);
		});
	}

	test("widening leaves a focused control that was scrolled away alone", async ({
		page,
	}) => {
		const { offerUpdate } = await openSettings(page);
		await offerUpdate();
		const { testPlex } = controls(page);
		await focusAt(testPlex, 165);
		await page.evaluate(() => window.scrollTo(0, 0));
		await expect(testPlex).not.toBeInViewport();
		await paint(page);
		await page.setViewportSize({ width: 412, height: 844 });
		await paint(page);
		await expect(testPlex).toBeFocused();
		await expect(testPlex).not.toBeInViewport();
		expect(await page.evaluate(() => window.scrollY)).toBe(0);
	});

	async function openTitleDuringUpdate(page: Page) {
		await page.setViewportSize({ width: 390, height: 700 });
		await mockPlexSettings(page);
		const rails = Array.from({ length: 5 }, (_, index) => ({
			id: `rail-${index + 1}`,
			title: `Rail ${index + 1}`,
			items: [railMovie(index + 1)],
		}));
		await page.route("**/api/v1/home", (route) =>
			route.fulfill({ json: { hero: [], rails } }),
		);
		await page.route("**/api/v1/title/movie/3", (route) =>
			route.fulfill({ status: 404, json: { detail: "Not found" } }),
		);
		const offerUpdate = await openCurrent(page, "/");
		const cards = page.locator("[data-rail-item]");
		await expect(cards).toHaveCount(5);
		const card = cards.nth(2);
		await card.focus();
		await card.evaluate((element) =>
			window.scrollBy(
				0,
				element.getBoundingClientRect().bottom - window.innerHeight + 4,
			),
		);
		await expect(card).toBeInViewport({ ratio: 1 });
		await card.click();
		await expect(page.getByRole("dialog")).toBeVisible();
		await offerUpdate();
		return card;
	}

	for (const action of ["Escape", "Close", "Back"]) {
		test(`${action} after a title update notice keeps the focused card in view`, async ({
			page,
		}) => {
			const card = await openTitleDuringUpdate(page);
			if (action === "Escape") await page.keyboard.press("Escape");
			else if (action === "Close")
				await page.getByRole("button", { name: "Close" }).tap();
			else await page.goBack();
			await expect(page.getByRole("dialog")).toHaveCount(0);
			await expect(page).toHaveURL(`${origin}/`);
			await paint(page);
			await expect(card).toBeFocused();
			await expect(card).toBeInViewport({ ratio: 1 });
			const header = page.locator("header");
			expect(await topOf(card)).toBeGreaterThanOrEqual(
				await header.evaluate(
					(element) => element.getBoundingClientRect().bottom,
				),
			);
		});
	}

	test("an update notice keeps a focused footer link in view", async ({
		page,
	}) => {
		await page.setViewportSize({ width: 372, height: 844 });
		const { offerUpdate } = await openSettings(page);
		const link = page.getByRole("link", { name: "TMDB", exact: true });
		await link.focus();
		await page.evaluate(() =>
			window.scrollTo(0, document.documentElement.scrollHeight),
		);
		await expect(link).toBeInViewport({ ratio: 1 });
		await offerUpdate();
		await expect(link).toBeFocused();
		expect(await unobscured(link)).toBe(true);
		await expect(link).toBeInViewport({ ratio: 1 });
	});

	test("a busy Reload now keeps focus, explains itself and ignores keys", async ({
		page,
	}) => {
		const { offerUpdate } = await openSettings(page);
		await offerUpdate();
		let documents = 0;
		page.on("request", (request) => {
			if (request.isNavigationRequest()) documents++;
		});
		const gate = Promise.withResolvers<void>();
		await page.route("**/api/v1/connection-test", async (route) => {
			await gate.promise;
			await route.fallback();
		});
		const { testPlex, reload } = controls(page);
		await reload.focus();
		// Start the work without moving focus.
		await testPlex.evaluate((button: HTMLButtonElement) => button.click());
		await expect(reload).toHaveAttribute("aria-disabled", "true");
		await expect(reload).toHaveAccessibleDescription(
			"Wait for the current operation to finish before reloading.",
		);
		await expect(reload).toBeFocused();
		await page.keyboard.press("Enter");
		await page.keyboard.press("Space");
		await expect(reload).toBeFocused();
		gate.resolve();
		await expect(page.getByText("Health: Working")).toBeVisible();
		await expect(reload).toBeEnabled();
		await expect(reload).toBeFocused();
		expect(documents).toBe(0);
	});

	// Just below the navbar, where a growing header would cover the focused
	// control, and just above the Save bar, where moving down would.
	for (const start of [80, 715]) {
		test(`returning to Settings scrolled to y=${start} offers an update without losing edits`, async ({
			page,
		}) => {
			let documents = 0;
			page.on("request", (request) => {
				if (request.isNavigationRequest()) documents++;
			});
			const { saved, offerUpdate } = await openSettings(page);
			const { testPlex, reload } = controls(page);
			await testPlex.tap();
			const draft = page.getByRole("radio", { name: /Remote 1/ });
			await draft.tap();
			await expect(draft).toBeChecked();
			await focusAt(testPlex, start);
			// Near the Save bar the draft starts offscreen.
			if (start === 80) expect(await unobscured(draft)).toBe(true);

			await offerUpdate();
			await expect(testPlex).toBeFocused();
			await expectClearOfBars(testPlex);
			if (start === 80) expect(await unobscured(draft)).toBe(true);

			const settled = await topOf(testPlex);
			for (const focused of [testPlex, reload]) {
				await focused.focus();
				for (let cycle = 0; cycle < 2; cycle++) {
					await setVisibility(page, "hidden");
					await setVisibility(page, "visible");
					await expect(focused).toBeFocused();
					expect(await topOf(testPlex)).toBeCloseTo(settled, 0);
				}
			}
			await expect(draft).toBeChecked();
			expect(saved).toEqual([]);
			expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
			expect(documents).toBe(1);
			await page.unroute("**/index.html");
			await Promise.all([page.waitForEvent("load"), reload.tap()]);
			await expect(page).toHaveURL(`${origin}/settings`);
			await expect(reload).toHaveCount(0);
		});
	}

	test("a later visit picks up an upgraded shell with the browser cache enabled", async ({
		page,
		context,
	}) => {
		// One worker owns the disposable build. Routing would disable Chromium's
		// cache and prevent it from reusing the aged page without revalidation.
		const shell = "/api/_e2e/shell?previous=";
		try {
			await expect(await page.request.post(`${shell}true`)).toBeOK();
			await page.goto("/settings");
			await expect(page).toHaveTitle("Previous build");
		} finally {
			await expect(await page.request.post(`${shell}false`)).toBeOK();
		}
		const next = await context.newPage();
		await next.goto("/settings");
		await expect(next).toHaveTitle("Tasterr");
		await expect(
			next.getByRole("button", { name: "Continue with Seerr" }),
		).toBeVisible();
	});

	test("Test Plex shows route choices on the first visit from Home", async ({
		page,
	}) => {
		await mockPlexSettings(page);
		await page.goto("/");
		await page.getByRole("button", { name: "Admin" }).tap();
		await page.getByRole("menuitem", { name: "Settings" }).tap();
		await expect(
			page.getByRole("heading", { name: "Seerr integration" }),
		).toBeVisible();
		await expect(page.getByText("Source: Saved")).toBeVisible();
		await page.getByRole("button", { name: "Test Plex" }).tap();
		await expect(page.getByText("Health: Working")).toBeVisible();
		await expect(page.getByRole("radio", { name: /Local 1/ })).toBeChecked();
		await expect(page.getByRole("radio", { name: /Remote 1/ })).toBeVisible();
	});
});

test("keyboard users can choose a verified Plex route and reset it", async ({
	page,
}) => {
	const { saved, remote } = await mockPlexSettings(page);
	await page.goto("/settings");
	await page.getByRole("button", { name: "Test Plex" }).press("Enter");
	await page.getByRole("radio", { name: /Local 1/ }).press("ArrowDown");
	await expect(page.getByRole("radio", { name: /Remote 1/ })).toBeChecked();
	expect(saved).toEqual([]);
	const save = page.getByRole("button", { name: "Save settings" });
	await save.press("Enter");
	await expect(page.getByText("Settings saved.")).toBeVisible();
	expect(saved).toEqual([remote]);
	await page
		.getByRole("checkbox", { name: /Reset to Automatic/ })
		.press("Space");
	await save.press("Enter");
	await expect(page.getByText("Source: Automatic")).toBeVisible();
	expect(saved).toEqual([remote, null]);
});

test("Trakt device link imports watched titles and excludes them from Trending", async ({
	page,
}) => {
	await signIn(page);
	await expect(
		page.getByRole("heading", { name: "Trending Now" }),
	).toBeVisible();
	await expect(
		page
			.getByRole("region", { name: "Trending Now" })
			.getByRole("link", { name: /Fixture Movie 105/ }),
	).toHaveCount(1);
	await page.goto("/account");
	await page.getByRole("button", { name: "Link Trakt" }).click();
	await expect(page.getByText("TEST1234")).toBeVisible();
	await expect(page.getByText("Fixture Trakt member")).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Unlink Trakt" }),
	).toBeVisible();
	await expect
		.poll(async () =>
			(await page.request.get("/api/v1/taste-onboarding")).json(),
		)
		.toEqual({ state: "done" });
	await page
		.getByRole("switch", { name: "Use Trakt history for recommendations" })
		.click();
	await expect
		.poll(async () => (await page.request.get("/api/v1/account")).json())
		.toMatchObject({ taste_sources: { trakt: false } });
	await expect(
		page.getByRole("switch", { name: "Use Trakt history for recommendations" }),
	).not.toBeChecked();
	await page.goto("/");
	await expect(
		page.getByRole("heading", { name: "Trending Now" }),
	).toBeVisible();
	const trending = page
		.getByRole("heading", { name: "Trending Now" })
		.locator("..");
	await expect(
		trending.getByRole("link", { name: /Fixture Movie 105/ }),
	).toHaveCount(0);
	await page.goto("/account");
	await page.getByRole("button", { name: "Unlink Trakt" }).click();
	await page
		.getByLabel("Also delete history imported from this account")
		.check();
	await page.getByRole("button", { name: "Confirm unlink" }).click();
	await expect(page.getByRole("button", { name: "Link Trakt" })).toBeVisible();
});

test("local login, browse, detail, and request use the real backend", async ({
	page,
}) => {
	const unexpectedOrigins = new Set<string>();
	page.on("request", (request) => {
		const requestOrigin = new URL(request.url()).origin;
		if (requestOrigin !== origin) {
			unexpectedOrigins.add(requestOrigin);
		}
	});

	await signIn(page);

	await expect(
		page.getByRole("heading", { name: "Trending Now" }),
	).toBeVisible();
	await page
		.getByRole("link", { name: /Fixture Movie 101/ })
		.first()
		.click();
	await expect(
		page.getByRole("dialog", { name: "Fixture Movie 101" }),
	).toBeVisible();

	await page.getByRole("button", { name: "Request", exact: true }).click();
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
	await page.getByRole("button", { name: "Request 4K", exact: true }).click();
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
	await expect(
		page.getByRole("button", { name: /^Request( 4K)?$/ }),
	).toHaveCount(0);
	await expect.poll(() => [...unexpectedOrigins]).toEqual([]);
});

test("missing 4K upgrade uses Seerr defaults and keeps standard available", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/title/movie/102");
	await expect(
		page.getByRole("dialog").getByText("Available", { exact: true }),
	).toBeVisible();
	const sent = page.waitForRequest(
		(request) =>
			request.url().endsWith("/api/v1/request") && request.method() === "POST",
	);
	await page.getByRole("button", { name: "Request 4K", exact: true }).click();
	expect((await sent).postDataJSON()).toEqual({
		media_type: "movie",
		tmdb_id: 102,
		is_4k: true,
	});
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
	await expect(
		page.getByRole("dialog").getByText("Available", { exact: true }),
	).toBeVisible();
});

test("phone advanced 4K selection supports cancellation and keyboard confirmation", async ({
	page,
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await signIn(page);
	await page.goto("/title/movie/104");
	await page.getByRole("button", { name: "Choose destination" }).click();
	await page
		.getByRole("combobox", { name: "Server", exact: true })
		.selectOption("1");
	await page.getByRole("button", { name: "Cancel", exact: true }).click();
	await expect(
		page.getByRole("combobox", { name: "Server", exact: true }),
	).toHaveCount(0);
	await page.getByRole("button", { name: "Choose destination" }).click();
	await page
		.getByRole("combobox", { name: "Server", exact: true })
		.selectOption("1");
	await page
		.getByRole("button", { name: "Confirm request", exact: true })
		.scrollIntoViewIfNeeded();
	await page.screenshot({ path: "test-results/request-picker-mobile.png" });
	const sent = page.waitForRequest(
		(request) =>
			request.url().endsWith("/api/v1/request") && request.method() === "POST",
	);
	await page
		.getByRole("button", { name: "Confirm request", exact: true })
		.focus();
	await page.keyboard.press("Enter");
	expect((await sent).postDataJSON()).toEqual({
		media_type: "movie",
		tmdb_id: 104,
		is_4k: true,
		server_id: 1,
		profile_id: 7,
		root_folder: "/4k",
	});
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
	expect(
		await page.evaluate(
			() => document.documentElement.scrollWidth <= window.innerWidth,
		),
	).toBe(true);
});

test("4K TV request keeps the whole-series contract", async ({ page }) => {
	await signIn(page);
	await page.goto("/title/tv/105");
	await page
		.getByRole("combobox", { name: "Quality", exact: true })
		.selectOption("4k");
	const sent = page.waitForRequest(
		(request) =>
			request.url().endsWith("/api/v1/request") && request.method() === "POST",
	);
	await page.getByRole("button", { name: "Request 4K", exact: true }).click();
	expect((await sent).postDataJSON()).toEqual({
		media_type: "tv",
		tmdb_id: 105,
		is_4k: true,
	});
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
});

test("phone TV season dialog sends only the chosen seasons", async ({
	page,
}) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await signIn(page);
	await page.goto("/title/tv/106");
	await page.getByRole("button", { name: "Request", exact: true }).click();
	const picker = page.getByRole("dialog", { name: "Choose seasons" });
	await expect(picker).toBeVisible();
	await expect(
		picker.getByRole("switch", { name: /Specials/ }),
	).toHaveAttribute("aria-checked", "false");
	await page.screenshot({
		path: "test-results/season-picker-default.png",
		animations: "disabled",
	});
	await picker.getByRole("switch", { name: /Season 1/ }).click();
	await picker.getByRole("switch", { name: /Specials/ }).click();
	await page.screenshot({
		path: "test-results/season-picker-chosen.png",
		animations: "disabled",
	});
	await picker.getByRole("button", { name: "Cancel", exact: true }).click();
	await expect(picker).toHaveCount(0);
	await expect(
		page.getByRole("dialog", { name: "Fixture Show 106" }),
	).toBeVisible();
	const request = page.getByRole("button", { name: "Request", exact: true });
	await request.click();
	await page.keyboard.press("Escape");
	await expect(picker).toHaveCount(0);
	await expect(
		page.getByRole("dialog", { name: "Fixture Show 106" }),
	).toBeVisible();
	await expect(request).toBeFocused();
	await request.click();
	await picker.getByRole("switch", { name: /Season 1/ }).click();
	const sent = page.waitForRequest(
		(request) =>
			request.url().endsWith("/api/v1/request") && request.method() === "POST",
	);
	await picker.getByRole("button", { name: "OK", exact: true }).click();
	expect((await sent).postDataJSON()).toEqual({
		media_type: "tv",
		tmdb_id: 106,
		seasons: [2, 3],
	});
	await expect(page.getByText("Requested ✓", { exact: true })).toBeVisible();
	expect(
		await page.evaluate(
			() => document.documentElement.scrollWidth <= window.innerWidth,
		),
	).toBe(true);
});

test("anime movie request returns to the same scrolled card through related details", async ({
	page,
}) => {
	const traffic = await watchTraffic(page);
	await signIn(page);
	await page.getByRole("link", { name: "Anime", exact: true }).click();
	// Spring 2026 is the newest quarter the fixture publishes.
	await expect(page).toHaveURL(/\/anime\?.*season=spring/);
	await page.getByLabel("Season", { exact: true }).selectOption("Winter");
	await expect(page).toHaveURL(/\/anime\?.*season=winter/);
	await expect(page.getByLabel("Year", { exact: true })).toHaveValue("2026");
	await expect(page.getByText("MyAnimeList via Tenrai").first()).toBeVisible();

	const card = page.getByRole("button", { name: /Copper Comet/ });
	await card.evaluate((element) => element.scrollIntoView({ block: "center" }));
	const scrollY = await page.evaluate(() => window.scrollY);
	expect(scrollY).toBeGreaterThan(0);
	await expect
		.poll(() =>
			page
				.locator('img[src*="/90101"]')
				.evaluate((image: HTMLImageElement) => image.naturalWidth),
		)
		.toBeGreaterThan(0);
	const seasonUrl = page.url();

	await card.click();
	const movie = page.getByRole("dialog", { name: "Fixture Movie 301" });
	await expect(movie).toBeVisible();
	const request = movie.getByRole("button", { name: "Request", exact: true });
	await expect(request).toBeEnabled();
	expect(traffic.mediaRequests).toEqual([]);
	await request.click();
	await expect(movie.getByText("Requested ✓", { exact: true })).toBeVisible();
	expect(traffic.mediaRequests).toEqual([
		{ media_type: "movie", tmdb_id: 301 },
	]);

	await movie.getByRole("link", { name: /Fixture Movie 302/ }).click();
	const related = page.getByRole("dialog", { name: "Fixture Movie 302" });
	await expect(related).toBeVisible();
	await related.getByRole("button", { name: "Close", exact: true }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);
	await expect(page).toHaveURL(seasonUrl);
	await expect(card).toBeFocused();
	await expect(card).toBeInViewport();
	await expect
		.poll(() => page.evaluate(() => window.scrollY))
		.toBeCloseTo(scrollY, 0);
	await expect(page.getByText("Requested", { exact: true })).toBeVisible();

	expect(traffic.posterReferers.length).toBeGreaterThan(0);
	expect(traffic.posterReferers.filter(Boolean)).toEqual([]);
	expect(traffic.unexpectedOrigins).toEqual([]);
});

test("partially available anime series cannot be requested again", async ({
	page,
}) => {
	const traffic = await watchTraffic(page);
	await signIn(page);
	await page.goto(winterAnime);
	const card = page.getByRole("button", { name: /Harbor Signals Season 2/ });
	await expect(card).toBeVisible();
	await page.getByRole("button", { name: "TV", exact: true }).click();
	await expect(page).toHaveURL(/format=tv/);
	await expect(page.getByRole("button", { name: /Copper Comet/ })).toHaveCount(
		0,
	);
	await card.scrollIntoViewIfNeeded();
	await expect(page.getByText("Partial", { exact: true })).toBeVisible();

	await card.click();
	const series = page.getByRole("dialog", { name: "Fixture Show 303" });
	await expect(series.getByText("Partial", { exact: true })).toBeVisible();
	// The 4K variant is still missing, so request options have finished loading.
	await expect(
		series.getByRole("button", { name: "Request 4K", exact: true }),
	).toBeEnabled();
	await expect(
		series.getByRole("option", { name: "Standard", exact: true }),
	).toHaveJSProperty("disabled", true);
	await expect(
		series.getByRole("button", { name: "Request", exact: true }),
	).toHaveCount(0);

	await series.getByRole("button", { name: "Close", exact: true }).click();
	await expect(page).toHaveURL(/format=tv/);
	await expect(card).toBeFocused();
	expect(traffic.mediaRequests).toEqual([]);
	expect(traffic.unexpectedOrigins).toEqual([]);
});

test("unresolved anime sequel opens a prefilled search for the member to choose", async ({
	page,
}) => {
	const traffic = await watchTraffic(page);
	await signIn(page);
	await page.goto(winterAnime);
	await page.setViewportSize({ width: 375, height: 812 });
	const grid = page.getByRole("list", { name: "Anime by member count" });
	await expect(grid).toBeVisible();
	expect(
		await grid.evaluate(
			(node) => getComputedStyle(node).gridTemplateColumns.split(" ").length,
		),
	).toBe(2);
	expect(
		await page.evaluate(
			() => document.documentElement.scrollWidth <= window.innerWidth,
		),
	).toBe(true);
	const matched = page.waitForResponse((response) =>
		response.url().endsWith("/api/v1/anime/seasons/2026/winter/90103/match"),
	);
	await page
		.getByRole("button", { name: /Ember Lantern Season 3 Part 2/ })
		.click();
	expect((await matched).status()).toBe(200);
	await expect(page).toHaveURL(
		(url) =>
			url.pathname === "/search" &&
			url.searchParams.get("q") === "Ember Lantern",
	);
	await expect(page.getByRole("searchbox")).toHaveValue("Ember Lantern");
	await expect(page.getByRole("dialog")).toHaveCount(0);

	await page.getByRole("link", { name: /Fixture Movie 103/ }).click();
	await expect(
		page.getByRole("dialog", { name: "Fixture Movie 103" }),
	).toBeVisible();
	expect(traffic.mediaRequests).toEqual([]);
	expect(traffic.unexpectedOrigins).toEqual([]);
});
