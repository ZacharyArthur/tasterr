import { useEffect, useRef, useState } from "react";
import { Link, NavLink } from "react-router";
import type { User } from "../lib/api";
import { useLogout } from "../lib/auth";
import { useResetRecommendations } from "../lib/taste";
import { UpdateNotice } from "./UpdateNotice";

export function Navbar({ user }: { user: User }) {
	const logout = useLogout();
	const reset = useResetRecommendations();
	const [menuOpen, setMenuOpen] = useState(false);
	const menuContainer = useRef<HTMLDivElement>(null);
	const trigger = useRef<HTMLButtonElement>(null);
	useEffect(() => {
		if (!menuOpen) return;
		const dismiss = (event: PointerEvent) => {
			if (!menuContainer.current?.contains(event.target as Node))
				setMenuOpen(false);
		};
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key === "Escape") {
				setMenuOpen(false);
				trigger.current?.focus();
			}
		};
		document.addEventListener("pointerdown", dismiss);
		document.addEventListener("keydown", onKeyDown);
		return () => {
			document.removeEventListener("pointerdown", dismiss);
			document.removeEventListener("keydown", onKeyDown);
		};
	}, [menuOpen]);
	const onReset = () => {
		setMenuOpen(false);
		// An explicit confirm gates the destructive wipe (media-browse spec).
		if (
			window.confirm(
				"Reset your recommendations? This deletes all taste signals, " +
					"including My List and Not interested, then re-imports history " +
					"from your enabled sources. Your source preferences are kept.",
			)
		) {
			reset.mutate();
		}
	};
	return (
		<header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 bg-app-bg/90 px-3 py-3 backdrop-blur sm:px-8">
			<UpdateNotice />
			<nav className="flex items-center gap-3 sm:gap-6">
				<Link
					to="/"
					className="text-xl font-bold tracking-tight text-app-text focus-visible:outline-2 focus-visible:outline-app-accent"
				>
					Tasterr
				</Link>
				{["Search", "Anime"].map((label) => (
					<NavLink
						key={label}
						to={`/${label.toLowerCase()}`}
						className="min-h-11 content-center text-sm text-app-subtle transition-colors hover:text-app-text focus-visible:outline-2 focus-visible:outline-app-accent aria-[current=page]:text-app-text aria-[current=page]:underline aria-[current=page]:decoration-app-accent aria-[current=page]:decoration-2 aria-[current=page]:underline-offset-8"
					>
						{label}
					</NavLink>
				))}
			</nav>
			<div className="flex items-center gap-3 text-sm">
				<div className="relative" ref={menuContainer}>
					<button
						ref={trigger}
						type="button"
						onClick={() => setMenuOpen((value) => !value)}
						aria-haspopup="menu"
						aria-expanded={menuOpen}
						aria-label={user.display_name}
						className="min-h-11 text-app-subtle transition-colors hover:text-app-text focus-visible:outline-2 focus-visible:outline-app-accent"
					>
						{user.display_name
							.trim()
							.split(/\s+/)
							.slice(0, 2)
							.map((part) => part[0])
							.join("")
							.toUpperCase()}
					</button>
					{menuOpen && (
						<div className="absolute right-0 top-full mt-2 w-56 rounded border border-app-border bg-app-panel p-1 shadow-lg">
							<p className="px-3 py-2 font-medium">{user.display_name}</p>
							<div role="menu">
								<Link
									to="/account"
									role="menuitem"
									onClick={() => setMenuOpen(false)}
									className="block min-h-11 rounded px-3 py-2 text-app-text hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-app-accent"
								>
									Account
								</Link>
								{user.is_admin && (
									<Link
										to="/settings"
										role="menuitem"
										onClick={() => setMenuOpen(false)}
										className="block min-h-11 rounded px-3 py-2 text-app-text hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-app-accent"
									>
										Settings
									</Link>
								)}
								<button
									role="menuitem"
									type="button"
									onClick={onReset}
									disabled={reset.isPending}
									className="min-h-11 w-full rounded px-3 py-2 text-left text-app-subtle transition-colors hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-app-accent disabled:opacity-60"
								>
									Reset recommendations
								</button>
							</div>
						</div>
					)}
				</div>
				<button
					type="button"
					onClick={() => logout.mutate()}
					disabled={logout.isPending}
					className="min-h-11 rounded border border-app-border px-3 py-1 text-app-subtle transition-colors hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-app-accent disabled:opacity-60"
				>
					Sign out
				</button>
			</div>
			{reset.isSuccess && (
				<output className="sr-only">Recommendations reset.</output>
			)}
			{reset.isError && (
				<span className="sr-only" role="alert">
					Could not reset recommendations.
				</span>
			)}
		</header>
	);
}
