import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { startFrontendUpdates } from "./frontendUpdates";
import { probeShell, runningIdentity } from "./shellProbe";

vi.mock("./shellProbe", () => ({
	runningIdentity: vi.fn(),
	probeShell: vi.fn(),
}));

const probe = vi.mocked(probeShell);
const reload = vi.fn();
const notify = vi.fn();
const blocked = vi.fn<() => boolean>();
const marker = "tasterr:frontend-reload";
let stop: () => void;
let visibility: DocumentVisibilityState;

function start() {
	stop = startFrontendUpdates(blocked, notify);
}

function show(state: DocumentVisibilityState) {
	visibility = state;
	document.dispatchEvent(new Event("visibilitychange"));
}

function pageshow(persisted: boolean) {
	window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted }));
}

const settle = () => vi.advanceTimersByTimeAsync(0);

beforeEach(() => {
	vi.useFakeTimers();
	vi.setSystemTime(0);
	visibility = "visible";
	vi.spyOn(document, "visibilityState", "get").mockImplementation(
		() => visibility,
	);
	vi.stubGlobal("performance", {
		getEntriesByType: () => [{ type: "navigate" }],
	});
	vi.stubGlobal("location", {
		get href() {
			return document.URL;
		},
		reload,
	});
	history.replaceState(null, "", "/search?q=test#results");
	vi.mocked(runningIdentity).mockReturnValue("A");
	probe.mockResolvedValue("mismatch");
	blocked.mockReturnValue(false);
});

afterEach(() => {
	stop();
	vi.restoreAllMocks();
	vi.resetAllMocks();
	vi.unstubAllGlobals();
	vi.useRealTimers();
	sessionStorage.clear();
	document.body.replaceChildren();
});

test("starts immediately and preserves the launch through router indexing", async () => {
	const replace = history.replaceState;
	start();
	expect(probe).toHaveBeenCalledWith("A", expect.any(AbortSignal));
	expect(reload).not.toHaveBeenCalled();
	history.replaceState({ idx: 0 }, "");
	pageshow(false);
	await settle();
	expect(reload).toHaveBeenCalledOnce();
	expect(notify).not.toHaveBeenCalled();
	expect(history.replaceState).toBe(replace);
	expect(location.href).toMatch(/\/search\?q=test#results$/);
	expect(sessionStorage.getItem(marker)).toBe("1");
});

test("an unknown running shell stays silent", async () => {
	vi.mocked(runningIdentity).mockReturnValue(null);
	start();
	await settle();
	expect(probe).not.toHaveBeenCalled();
	expect(notify).not.toHaveBeenCalled();
});

test("checks on visible returns only, with no queued, focus or route checks", async () => {
	probe.mockRejectedValueOnce(new Error("offline"));
	start();
	await settle();
	show("hidden");
	vi.setSystemTime(59_999);
	show("visible");
	pageshow(true);
	await vi.advanceTimersByTimeAsync(60_000);
	window.dispatchEvent(new Event("focus"));
	history.pushState(null, "", "/");
	pageshow(false);
	show("hidden");
	pageshow(true);
	expect(probe).toHaveBeenCalledTimes(1);
	show("visible");
	pageshow(true);
	await settle();
	expect(probe).toHaveBeenCalledTimes(2);
	expect(reload).not.toHaveBeenCalled();
	expect(notify.mock.calls).toEqual([[true]]);
});

test.each([60_000, -1])(
	"supersedes suspended work on return at %i ms",
	async (now) => {
		sessionStorage.setItem(marker, "1");
		probe.mockResolvedValueOnce("match");
		const timers = vi.spyOn(globalThis, "setTimeout");
		start();
		const expired = timers.mock.calls[0][0];
		vi.setSystemTime(now);
		pageshow(true);
		show("visible");
		expect(probe).toHaveBeenCalledTimes(2);
		expect(probe.mock.calls[0][1].aborted).toBe(true);
		if (typeof expired === "function") expired();
		expect(probe.mock.calls[1][1].aborted).toBe(false);
		await settle();
		expect(notify.mock.calls).toEqual([[true]]);
		expect(sessionStorage.getItem(marker)).toBe("1");
		vi.setSystemTime(now + 59_999);
		pageshow(true);
		expect(probe).toHaveBeenCalledTimes(2);
	},
);

test("aborts through body reading at five seconds and never polls", async () => {
	probe.mockImplementationOnce(() => new Promise(() => {}));
	start();
	const signal = probe.mock.calls[0][1];
	await vi.advanceTimersByTimeAsync(4_999);
	pageshow(true);
	expect(signal.aborted).toBe(false);
	await vi.advanceTimersByTimeAsync(1);
	expect(signal.aborted).toBe(true);
	await vi.advanceTimersByTimeAsync(60_000);
	expect(probe).toHaveBeenCalledOnce();
	expect(notify).not.toHaveBeenCalled();
});

test.each([-1, 5_000])(
	"discards a completion at %i ms before the timer runs",
	async (now) => {
		start();
		vi.setSystemTime(now);
		await settle();
		expect(notify).not.toHaveBeenCalled();
		expect(reload).not.toHaveBeenCalled();
	},
);

test("pagehide cancels the launch, restoration checks again and teardown detaches", async () => {
	const push = history.pushState;
	start();
	window.dispatchEvent(new Event("pagehide"));
	expect(probe.mock.calls[0][1].aborted).toBe(true);
	expect(history.pushState).toBe(push);
	vi.setSystemTime(60_000);
	pageshow(true);
	await settle();
	expect(notify.mock.calls).toEqual([[true]]);
	expect(reload).not.toHaveBeenCalled();
	vi.setSystemTime(120_000);
	show("visible");
	stop();
	expect(probe.mock.calls[2][1].aborted).toBe(true);
	vi.setSystemTime(180_000);
	pageshow(true);
	show("visible");
	await settle();
	expect(probe).toHaveBeenCalledTimes(3);
	expect(notify).toHaveBeenCalledOnce();
	expect(vi.getTimerCount()).toBe(0);
});

test.each(["hidden", "hide", "resume", "restore"])(
	"retains a prompt-only mismatch on %s",
	async (scenario) => {
		if (scenario === "hidden") visibility = "hidden";
		start();
		if (scenario === "hide" || scenario === "resume") show("hidden");
		if (scenario === "resume") show("visible");
		if (scenario === "restore") pageshow(true);
		await settle();
		expect(notify).toHaveBeenCalledWith(true);
		expect(reload).not.toHaveBeenCalled();
	},
);

test.each([
	"pointerdown",
	"touchstart",
	"keydown",
	"click",
	"input",
	"change",
	"submit",
	"wheel",
	"scroll",
	"popstate",
	"hashchange",
])("latches %s before the result", async (event) => {
	start();
	document.body.dispatchEvent(new Event(event));
	await settle();
	expect(reload).not.toHaveBeenCalled();
	expect(notify).toHaveBeenCalledWith(true);
});

test.each(["pushState", "replaceState"] as const)(
	"latches %s even after returning to the launch URL",
	async (method) => {
		const initial = location.href;
		start();
		history[method]({ idx: 0 }, "", "/account");
		history.replaceState(null, "", initial);
		await settle();
		expect(reload).not.toHaveBeenCalled();
		expect(notify).toHaveBeenCalledWith(true);
	},
);

test("ignores only the first router index replacement", async () => {
	start();
	history.replaceState({ idx: 0 }, "");
	history.replaceState({ idx: 0 }, "");
	await settle();
	expect(reload).not.toHaveBeenCalled();
	expect(notify).toHaveBeenCalledWith(true);
});

test.each(["reload", "back_forward", undefined])(
	"never automatically reloads navigation type %s",
	async (type) => {
		vi.stubGlobal("performance", {
			getEntriesByType: () => (type ? [{ type }] : []),
		});
		start();
		await settle();
		expect(reload).not.toHaveBeenCalled();
		expect(notify).toHaveBeenCalledWith(true);
	},
);

test.each(["activated", "scroll", "autofill", "blocked"])(
	"rechecks %s at the decision without reading credentials",
	async (risk) => {
		start();
		if (risk === "activated")
			vi.stubGlobal("navigator", { userActivation: { hasBeenActive: true } });
		if (risk === "scroll") vi.stubGlobal("scrollY", 1);
		if (risk === "blocked") blocked.mockReturnValue(true);
		const input = document.createElement("input");
		input.type = "password";
		const read = vi.spyOn(input, "value", "get");
		if (risk === "autofill") document.body.append(input);
		await settle();
		blocked.mockReturnValue(false);
		expect(read).not.toHaveBeenCalled();
		expect(reload).not.toHaveBeenCalled();
		expect(notify).toHaveBeenCalledWith(true);
		expect(sessionStorage.getItem(marker)).toBeNull();
	},
);

test.each(["missing", "read", "write", "unverified", "unexpected", "reload"])(
	"prompts on %s failure",
	async (failure) => {
		const denied = () => {
			throw new Error("denied");
		};
		if (failure === "missing") vi.stubGlobal("sessionStorage", undefined);
		if (failure === "read")
			vi.spyOn(Storage.prototype, "getItem").mockImplementation(denied);
		if (failure === "write")
			vi.spyOn(Storage.prototype, "setItem").mockImplementation(denied);
		if (failure === "unverified")
			vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {});
		if (failure === "unexpected") sessionStorage.setItem(marker, "");
		if (failure === "reload") reload.mockImplementationOnce(denied);
		start();
		await settle();
		expect(reload).toHaveBeenCalledTimes(failure === "reload" ? 1 : 0);
		expect(notify).toHaveBeenCalledWith(true);
	},
);

test("one tab attempt survives alternating builds and failures until a match", async () => {
	for (const identity of ["A", "A", "B"]) {
		vi.mocked(runningIdentity).mockReturnValue(identity);
		start();
		await settle();
		stop();
	}
	expect(reload).toHaveBeenCalledOnce();
	expect(notify.mock.calls).toEqual([[true], [true]]);
	probe.mockResolvedValueOnce("unknown").mockResolvedValueOnce("match");
	start();
	await settle();
	expect(sessionStorage.getItem(marker)).toBe("1");
	expect(notify).toHaveBeenCalledTimes(2);
	vi.setSystemTime(60_000);
	pageshow(true);
	await settle();
	expect(notify).toHaveBeenLastCalledWith(false);
	expect(sessionStorage.getItem(marker)).toBeNull();
	stop();
	start();
	await settle();
	expect(reload).toHaveBeenCalledTimes(2);
});
