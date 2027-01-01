import {
	useEffect,
	useId,
	useLayoutEffect,
	useRef,
	useState,
	useSyncExternalStore,
} from "react";
import { isWorkPending, subscribeWork } from "../lib/updateWork";

const warning = "An update is available. Reloading clears unsaved changes.";
const changes = new EventTarget();
let available = false;
let announced = false;

export function setUpdateAvailable(value: boolean) {
	if (available === value) return;
	available = value;
	announced = false;
	changes.dispatchEvent(new Event("change"));
}

function subscribe(listener: () => void) {
	changes.addEventListener("change", listener);
	document.addEventListener("visibilitychange", listener);
	return () => {
		changes.removeEventListener("change", listener);
		document.removeEventListener("visibilitychange", listener);
	};
}

function noticeState() {
	if (!available) return "none";
	return document.visibilityState === "visible" ? "visible" : "hidden";
}

type FocusRange = { focus: Element; minScroll: number; maxScroll: number };

function keepFocusInView(
	header: HTMLElement,
	growth?: number,
	previous?: FocusRange,
) {
	if (
		noticeState() !== "visible" ||
		document.getElementById("shell-background")?.inert
	)
		return;
	const focus = document.activeElement;
	if (!focus || focus.closest("[data-sticky-actions]")) return;
	const region = focus.closest("main, footer");
	if (!region) return;
	const actions = region.querySelector("[data-sticky-actions]");
	const top = header.getBoundingClientRect().bottom;
	const bottom = actions?.getBoundingClientRect().top ?? window.innerHeight;
	const rect = focus.getBoundingClientRect();
	// Width changes can reflow the whole page. Remember where focus was visible
	// in document coordinates so scrolling away before a resize still wins.
	const range = {
		focus,
		minScroll: window.scrollY + rect.top - bottom,
		maxScroll: window.scrollY + rect.bottom - top,
	};
	if (previous?.focus === focus) {
		if (
			window.scrollY <= previous.minScroll ||
			window.scrollY >= previous.maxScroll
		)
			return range;
	} else if (growth === undefined) {
		if (rect.bottom <= 0 || rect.top >= window.innerHeight) return range;
	} else if (rect.bottom <= top || rect.top >= bottom + growth) return range;
	if (rect.bottom > bottom) window.scrollBy(0, Math.ceil(rect.bottom - bottom));
	else if (rect.top < top) window.scrollBy(0, Math.floor(rect.top - top));
	return range;
}

export function reloadBlocked() {
	return (
		isWorkPending() || !!document.getElementById("shell-background")?.inert
	);
}

export function UpdateNotice({ reload = () => location.reload() }) {
	const state = useSyncExternalStore(subscribe, noticeState);
	const [show, setShow] = useState(state === "visible");
	const busy = useSyncExternalStore(subscribeWork, isWorkPending);
	const reasonId = useId();
	const live = useRef<HTMLOutputElement>(null);
	const row = useRef<HTMLDivElement>(null);

	// Defer the first display, but preserve layout and focus on later returns.
	useLayoutEffect(() => {
		if (state !== "hidden") setShow(state === "visible");
	}, [state]);

	useLayoutEffect(() => {
		const notice = row.current;
		if (!show || !notice) return;
		const header = notice.closest("header") ?? notice;
		let height = header.offsetHeight;
		let width = header.offsetWidth;
		let range = keepFocusInView(header, notice.offsetHeight);
		let frame: number | undefined;
		const onFocus = () => {
			if (frame !== undefined) cancelAnimationFrame(frame);
			range = keepFocusInView(header);
			const target = range?.focus;
			if (!target) return;
			// History can restore scroll after a closing dialog returns focus.
			frame = requestAnimationFrame(() => {
				frame = undefined;
				if (document.activeElement === target) range = keepFocusInView(header);
			});
		};
		const onResize = () => {
			const nextHeight = header.offsetHeight;
			const nextWidth = header.offsetWidth;
			if (nextHeight === height && nextWidth === width) return;
			range = keepFocusInView(
				header,
				nextHeight - height,
				nextWidth !== width ? range : undefined,
			);
			height = nextHeight;
			width = nextWidth;
		};
		const observer =
			typeof ResizeObserver === "undefined"
				? null
				: new ResizeObserver(onResize);
		observer?.observe(header);
		document.addEventListener("focusin", onFocus);
		return () => {
			if (frame !== undefined) cancelAnimationFrame(frame);
			observer?.disconnect();
			document.removeEventListener("focusin", onFocus);
		};
	}, [show]);

	useEffect(() => {
		const output = live.current;
		if (!output) return;
		if (!show) {
			output.textContent = "";
			return;
		}
		if (state !== "visible" || announced) return;
		const background = document.getElementById("shell-background");
		const announce = () => {
			if (background?.inert || noticeState() !== "visible" || announced) return;
			announced = true;
			output.textContent = warning;
		};
		if (!background?.inert) return announce();
		const observer = new MutationObserver(announce);
		observer.observe(background, { attributeFilter: ["inert"] });
		return () => observer.disconnect();
	}, [show, state]);

	return (
		<>
			<output className="sr-only" ref={live} />
			{show && (
				<div
					ref={row}
					data-update-notice
					className="sticky top-0 z-20 flex w-full flex-wrap items-center gap-x-3 gap-y-1 border-b border-app-border bg-app-panel px-3 py-2 text-sm text-app-text"
				>
					<p className="min-w-40 flex-1">
						{warning}
						{busy && (
							<span id={reasonId} className="block text-app-subtle">
								Wait for the current operation to finish before reloading.
							</span>
						)}
					</p>
					<button
						type="button"
						aria-disabled={busy}
						aria-describedby={busy ? reasonId : undefined}
						className="min-h-11 rounded border border-app-border px-3 font-semibold hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-app-accent aria-disabled:opacity-60"
						onClick={() => {
							if (!busy && noticeState() === "visible" && !reloadBlocked())
								reload();
						}}
					>
						Reload now
					</button>
				</div>
			)}
		</>
	);
}
