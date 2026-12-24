import { useCallback, useEffect, useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import { MediaCard } from "../components/MediaCard";
import { AvailabilityContext, useAvailabilityMap } from "../lib/availability";
import { useSearch } from "../lib/browse";
import { useDebounced } from "../lib/useDebounced";

export function Search() {
	const [params, setParams] = useSearchParams();
	const location = useLocation();
	// Our URL replacements share one draft, even if another edit lands mid-navigation.
	const key =
		(location.state as { searchEntry?: string } | null)?.searchEntry ??
		location.key;
	const query = params.get("q") ?? "";
	const manual = params.has("manual");
	const [edit, setEdit] = useState<{ key: string; text: string }>();
	const text = edit?.key === key ? edit.text : query;
	const settled = useDebounced(edit, 300);
	const results = useSearch(manual ? "" : query);
	const data = manual ? undefined : results.data;
	const availability = useAvailabilityMap(data?.results ?? []);

	const commit = useCallback(() => {
		setParams(text ? { q: text } : {}, {
			replace: true,
			state: { searchEntry: key },
		});
	}, [key, setParams, text]);

	useEffect(() => {
		if (manual && text.trim() === query.trim()) return;
		if (settled === edit && text !== query) commit();
	}, [edit, settled, text, query, manual, commit]);

	return (
		<main className="flex flex-col gap-6 p-4 sm:p-8">
			<form
				className="flex w-full max-w-xl flex-col gap-3"
				onSubmit={(event) => {
					event.preventDefault();
					if (manual || text !== query) commit();
				}}
			>
				{manual && (
					<p role="alert" className="text-app-subtle">
						Matching failed. Search for this title or edit the name to try
						again.
					</p>
				)}
				<div className="flex gap-2">
					<input
						type="search"
						aria-label="Search movies and shows"
						value={text}
						placeholder="Search movies and shows"
						onChange={(event) => setEdit({ key, text: event.target.value })}
						className="min-h-11 w-full min-w-0 rounded border border-app-border bg-app-surface px-4 py-2 text-app-text placeholder:text-app-muted-text focus-visible:outline-2 focus-visible:outline-app-accent"
					/>
					{manual && (
						<button
							type="submit"
							className="min-h-11 rounded bg-app-accent px-4 font-medium text-white focus-visible:outline-2 focus-visible:outline-app-text"
						>
							Search
						</button>
					)}
				</div>
			</form>

			{!manual && results.isPending && query.trim() && (
				<p className="text-app-subtle">Searching…</p>
			)}
			{!manual && results.isError && (
				<p className="text-status-error">Search failed — try again.</p>
			)}
			{data && data.results.length === 0 && (
				<p className="text-app-subtle">No results for “{query}”.</p>
			)}
			{data && data.results.length > 0 && (
				<AvailabilityContext.Provider value={availability.data ?? {}}>
					<div className="flex flex-wrap gap-4">
						{data.results.map((item) => (
							<MediaCard key={`${item.media_type}-${item.id}`} item={item} />
						))}
					</div>
				</AvailabilityContext.Provider>
			)}
		</main>
	);
}
