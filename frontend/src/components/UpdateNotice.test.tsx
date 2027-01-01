import {
	act,
	cleanup,
	fireEvent,
	render,
	screen,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { holdWork } from "../lib/updateWork";
import { AccountDialog } from "./AccountDialog";
import {
	reloadBlocked,
	setUpdateAvailable,
	UpdateNotice,
} from "./UpdateNotice";

afterEach(() => {
	cleanup();
	setUpdateAvailable(false);
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

test("a notice preserves work and checks the latest operation at activation", () => {
	const reload = vi.fn();
	render(
		<>
			<UpdateNotice reload={reload} />
			<input defaultValue="draft" />
		</>,
	);
	const draft = screen.getByRole("textbox");
	draft.focus();
	act(() => setUpdateAvailable(true));
	const button = screen.getByRole("button", { name: "Reload now" });
	expect(document.activeElement).toBe(draft);
	expect(screen.getByRole("status").textContent).toContain("unsaved");
	button.focus();
	expect(document.activeElement).toBe(button);
	let release = () => {};
	act(() => {
		release = holdWork();
		fireEvent.click(button);
	});
	expect(button.hasAttribute("disabled")).toBe(false);
	expect(button.getAttribute("aria-disabled")).toBe("true");
	expect(document.activeElement).toBe(button);
	expect(
		screen.getByRole("button", {
			description: /Wait for the current operation/,
		}),
	).toBe(button);
	fireEvent.click(button);
	act(() => {
		release();
		fireEvent.click(button);
	});
	expect(reload).not.toHaveBeenCalled();
	expect(button.getAttribute("aria-disabled")).toBe("false");
	expect(button.hasAttribute("aria-describedby")).toBe(false);
	expect(screen.queryByText(/Wait for/)).toBeNull();
	expect(document.activeElement).toBe(button);
	fireEvent.click(button);
	expect(reload).toHaveBeenCalledOnce();
	act(() => setUpdateAvailable(false));
	expect(screen.queryByRole("button")).toBeNull();
	expect(screen.getByRole("status").textContent).toBe("");
});

function mockHeaderResize() {
	let resize = () => {};
	const observe = vi.fn();
	const disconnect = vi.fn();
	vi.stubGlobal(
		"ResizeObserver",
		class {
			constructor(callback: () => void) {
				resize = callback;
			}
			observe = observe;
			disconnect = disconnect;
		},
	);
	return { observe, disconnect, resize: () => resize() };
}

test("new focus clears the header and wrapping respects the Save bar and scroll position", () => {
	const scroll = vi.fn();
	vi.stubGlobal("scrollBy", scroll);
	vi.stubGlobal("innerHeight", 844);
	const { observe, disconnect, resize } = mockHeaderResize();
	render(
		<>
			<header>
				<UpdateNotice />
			</header>
			<main>
				<input />
				<div data-sticky-actions>Save</div>
			</main>
		</>,
	);
	const header = screen.getByRole("banner");
	const field = screen.getByRole("textbox");
	let height = 148;
	let y = 80;
	vi.spyOn(header, "offsetHeight", "get").mockImplementation(() => height);
	vi.spyOn(header, "getBoundingClientRect").mockImplementation(
		() => new DOMRect(0, 0, 373, height),
	);
	vi.spyOn(field, "getBoundingClientRect").mockImplementation(
		() => new DOMRect(0, y, 100, 44),
	);
	vi.spyOn(screen.getByText("Save"), "getBoundingClientRect").mockReturnValue(
		new DOMRect(0, 767, 373, 77),
	);
	act(() => setUpdateAvailable(true));
	expect(observe).toHaveBeenCalledWith(header);
	field.focus();
	expect(scroll).toHaveBeenCalledWith(0, -68);
	y = 723 + 16;
	height += 16;
	resize();
	expect(scroll).toHaveBeenLastCalledWith(0, 16);
	y = 790;
	height += 16;
	resize();
	expect(scroll).toHaveBeenCalledTimes(2);
	act(() => setUpdateAvailable(false));
	expect(disconnect).toHaveBeenCalledOnce();
});

test.each([
	[360, 153, 65],
	[390, 137, 85],
])(
	"widening from %i keeps previously visible focus clear of the header",
	(width, height, nextY) => {
		const scroll = vi.fn();
		vi.stubGlobal("scrollBy", scroll);
		const { resize } = mockHeaderResize();
		render(
			<>
				<header>
					<UpdateNotice />
				</header>
				<main>
					<input />
				</main>
			</>,
		);
		const header = screen.getByRole("banner");
		const field = screen.getByRole("textbox");
		const headerWidth = vi.spyOn(header, "offsetWidth", "get");
		const headerHeight = vi.spyOn(header, "offsetHeight", "get");
		headerWidth.mockReturnValue(width);
		headerHeight.mockReturnValue(height);
		vi.spyOn(header, "getBoundingClientRect").mockImplementation(
			() => new DOMRect(0, 0, header.offsetWidth, header.offsetHeight),
		);
		const rect = vi.spyOn(field, "getBoundingClientRect");
		rect.mockReturnValue(new DOMRect(0, 165, 100, 44));
		act(() => setUpdateAvailable(true));
		field.focus();
		headerWidth.mockReturnValue(412);
		headerHeight.mockReturnValue(137);
		rect.mockReturnValue(new DOMRect(0, nextY, 100, 44));
		resize();
		expect(scroll).toHaveBeenCalledWith(0, nextY - 137);

		// Scroll past the control before narrowing back to the original width.
		vi.stubGlobal("scrollY", 100);
		headerWidth.mockReturnValue(width);
		headerHeight.mockReturnValue(height);
		rect.mockReturnValue(new DOMRect(0, 65, 100, 44));
		resize();
		expect(scroll).toHaveBeenCalledOnce();
	},
);

test("focus is rechecked once after history restores scroll on dialog close", () => {
	const scroll = vi.fn();
	vi.stubGlobal("scrollBy", scroll);
	vi.stubGlobal("innerHeight", 700);
	const frame = vi.spyOn(window, "requestAnimationFrame").mockReturnValue(1);
	const cancel = vi.spyOn(window, "cancelAnimationFrame");
	render(
		<>
			<UpdateNotice />
			<main>
				<button type="button">Card</button>
			</main>
		</>,
	);
	act(() => setUpdateAvailable(true));
	const card = screen.getByRole("button", { name: "Card" });
	const rect = vi.spyOn(card, "getBoundingClientRect");
	rect.mockReturnValue(new DOMRect(0, 496, 100, 200));
	card.focus();
	expect(scroll).not.toHaveBeenCalled();
	rect.mockReturnValue(new DOMRect(0, 565, 100, 200));
	frame.mock.calls[0][0](0);
	expect(scroll).toHaveBeenCalledWith(0, 65);
	expect(frame).toHaveBeenCalledOnce();
	card.blur();
	card.focus();
	act(() => setUpdateAvailable(false));
	expect(cancel).toHaveBeenCalledWith(1);
});

test("insertion keeps footer focus inside the viewport below Settings actions", () => {
	const scroll = vi.fn();
	vi.stubGlobal("scrollBy", scroll);
	vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(80);
	render(
		<>
			<UpdateNotice />
			<main>
				<div data-sticky-actions>Save</div>
			</main>
			<footer>
				<a href="/">TMDB</a>
			</footer>
		</>,
	);
	const link = screen.getByRole("link");
	vi.spyOn(link, "getBoundingClientRect").mockReturnValue(
		new DOMRect(0, window.innerHeight + 10, 50, 16),
	);
	link.focus();
	act(() => setUpdateAvailable(true));
	expect(scroll).toHaveBeenCalledWith(0, 26);
});

test("hidden results wait for visibility and auth transitions do not repeat them", () => {
	const visibility = vi.spyOn(document, "visibilityState", "get");
	visibility.mockReturnValue("hidden");
	const view = render(<UpdateNotice />);
	act(() => setUpdateAvailable(true));
	expect(screen.queryByRole("button")).toBeNull();
	visibility.mockReturnValue("visible");
	fireEvent(document, new Event("visibilitychange"));
	expect(screen.getByRole("status").textContent).toContain("unsaved");
	view.rerender(<UpdateNotice key="new session" />);
	act(() => setUpdateAvailable(true));
	expect(screen.getByRole("button", { name: "Reload now" })).toBeTruthy();
	expect(screen.getByRole("status").textContent).toBe("");
});

test.each([true, false])(
	"nested dialogs defer feedback until the last closes (match intervenes: %s)",
	async (match) => {
		const reload = vi.fn();
		render(
			<div id="shell-background">
				<UpdateNotice reload={reload} />
			</div>,
		);
		// jsdom lacks the browser's reflected inert property.
		const background = document.getElementById("shell-background");
		if (!background) throw new Error("Missing shell");
		Object.defineProperty(background, "inert", {
			get: () => background.hasAttribute("inert"),
			// Setting it again records a mutation, which toggleAttribute would not.
			set: (value) =>
				value
					? background.setAttribute("inert", "")
					: background.removeAttribute("inert"),
		});
		const flushMutations = () => act(async () => {});
		const dialog = (title: string) => (
			<AccountDialog title={title} onCancel={() => {}}>
				{title}
			</AccountDialog>
		);
		const outer = render(dialog("Outer"));
		act(() => setUpdateAvailable(true));
		const status = screen.getByRole("status");
		const inner = render(dialog("Inner"));
		await flushMutations();
		expect(status.textContent).toBe("");
		fireEvent.click(screen.getByRole("button", { name: "Reload now" }));
		expect(reload).not.toHaveBeenCalled();
		inner.unmount();
		await flushMutations();
		expect(reloadBlocked()).toBe(true);
		expect(status.textContent).toBe("");
		if (match) act(() => setUpdateAvailable(false));
		outer.unmount();
		await flushMutations();
		expect(reloadBlocked()).toBe(false);
		if (match) expect(status.textContent).toBe("");
		else expect(status.textContent).toContain("unsaved");
	},
);
