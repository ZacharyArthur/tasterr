import { probeShell, runningIdentity } from "./shellProbe";

const marker = "tasterr:frontend-reload";
const deadline = 5_000;
const cooldown = 60_000;

function safeToReload() {
	if (
		document.visibilityState !== "visible" ||
		navigator.userActivation?.hasBeenActive ||
		window.scrollX ||
		window.scrollY ||
		document.querySelector("textarea, select, [contenteditable]")
	) {
		return false;
	}
	// Assume text fields may contain restored or autofilled credentials.
	for (const input of Array.from(document.querySelectorAll("input"))) {
		if (input.type === "hidden") continue;
		if (input.type !== "checkbox" && input.type !== "radio") return false;
		if (input.checked !== input.defaultChecked) return false;
	}
	return true;
}

function watchLaunch(blocked: () => boolean) {
	const launch = new AbortController();
	const { signal } = launch;
	const cancel = () => launch.abort();
	const url = location.href;
	const navigation = performance.getEntriesByType?.("navigation")[0] as
		| PerformanceNavigationTiming
		| undefined;

	if (
		navigation?.type !== "navigate" ||
		("wasDiscarded" in document && document.wasDiscarded) ||
		!safeToReload() ||
		blocked()
	) {
		cancel();
	} else {
		for (const event of [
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
		]) {
			window.addEventListener(event, cancel, {
				capture: true,
				passive: true,
				signal,
			});
		}

		// SPA history writes emit no popstate, even on an away-and-back trip.
		const { pushState, replaceState } = history;
		const push: History["pushState"] = (...args) => {
			cancel();
			pushState.apply(history, args);
		};
		const replace: History["replaceState"] = (...args) => {
			const fresh = history.state == null;
			replaceState.apply(history, args);
			// BrowserRouter initializes the current entry's index on mount.
			if (
				fresh &&
				location.href === url &&
				history.state?.idx === 0 &&
				Object.keys(history.state).length === 1
			) {
				return;
			}
			cancel();
		};
		signal.addEventListener("abort", () => {
			if (history.pushState === push) history.pushState = pushState;
			if (history.replaceState === replace) history.replaceState = replaceState;
		});
		try {
			history.pushState = push;
			history.replaceState = replace;
		} catch {
			cancel();
		}
	}

	function eligible() {
		return (
			!signal.aborted && location.href === url && safeToReload() && !blocked()
		);
	}

	function reload() {
		try {
			if (!eligible() || sessionStorage.getItem(marker) !== null) return false;
			sessionStorage.setItem(marker, "1");
			if (sessionStorage.getItem(marker) !== "1" || !eligible()) return false;
			cancel();
			location.reload();
			return true;
		} catch {
			return false;
		}
	}

	return { cancel, reload };
}

export function startFrontendUpdates(
	blocked: () => boolean,
	notify: (available: boolean) => void,
): () => void {
	const identity = runningIdentity();
	if (!identity) return () => {};

	const launch = watchLaunch(blocked);
	const listeners = new AbortController();
	const { signal } = listeners;
	let started = Date.now();
	let pending: (() => void) | undefined;

	const check = async () => {
		const request = new AbortController();
		function cancel() {
			if (pending !== cancel) return;
			pending = undefined;
			clearTimeout(timer);
			launch.cancel();
			request.abort();
		}
		pending = cancel;
		const timer = setTimeout(cancel, deadline);
		try {
			const result = await probeShell(identity, request.signal).catch(
				() => "unknown",
			);
			const elapsed = Date.now() - started;
			if (pending !== cancel || elapsed < 0 || elapsed >= deadline) return;
			if (result === "match") {
				try {
					sessionStorage.removeItem(marker);
				} catch {
					// A stale marker can only suppress a future automatic attempt.
				}
				notify(false);
			} else if (result === "mismatch" && !launch.reload()) {
				notify(true);
			}
		} finally {
			cancel();
		}
	};

	function resume() {
		launch.cancel();
		if (document.visibilityState !== "visible") return;
		const now = Date.now();
		const elapsed = now - started;
		if (elapsed < 0 || elapsed >= deadline) pending?.();
		if (elapsed >= 0 && elapsed < cooldown) return;
		started = now;
		void check();
	}

	document.addEventListener("visibilitychange", resume, { signal });
	window.addEventListener(
		"pageshow",
		(event) => {
			if (event.persisted) resume();
		},
		{ signal },
	);
	window.addEventListener("pagehide", () => pending?.(), { signal });
	void check();

	return () => {
		listeners.abort();
		pending?.();
	};
}
