// Thin typed wrapper over fetch. Types come from the generated OpenAPI schema
// (src/lib/api.gen.ts, regenerated via `just types`) — never hand-written twice.
import type { components } from "./api.gen";

export type User = components["schemas"]["UserResponse"];
export type AuthMethods = components["schemas"]["AuthMethodsResponse"];
export type JellyfinCredentials = components["schemas"]["JellyfinLoginRequest"];
export type AccountResponse = components["schemas"]["AccountResponse"];
export type AccountProvider = components["schemas"]["AccountProvider"];
export type TraktDeviceResponse = components["schemas"]["TraktDeviceResponse"];
export type TraktPollResponse = components["schemas"]["TraktPollResponse"];
export type TasteSourceBody = components["schemas"]["TasteSourceBody"];
export type TasteSource = TasteSourceBody["source"];
export type SeerrLinkBody = Pick<
	components["schemas"]["SeerrLinkBody"],
	"method"
> &
	Partial<Omit<components["schemas"]["SeerrLinkBody"], "method">>;
export type PinCreateResponse = components["schemas"]["PinCreateResponse"];
export type PinPollResponse = components["schemas"]["PinPollResponse"];
export type PublicConfig = components["schemas"]["PublicConfig"];
export type HomeFeed = components["schemas"]["HomeFeed"];
export type RailsPage = components["schemas"]["RailsPage"];
export type Rail = components["schemas"]["Rail"];
export type HeroSlide = components["schemas"]["HeroSlide"];
export type MediaSummary = components["schemas"]["MediaSummary"];
export type MediaDetail = components["schemas"]["MediaDetail"];
export type SeasonSummary = components["schemas"]["SeasonSummary"];
export type SearchResponse = components["schemas"]["SearchResponse"];
export type AnimePeriod = components["schemas"]["AnimePeriod"];
export type AnimeInventory = components["schemas"]["AnimeInventory"];
export type AnimeCard = components["schemas"]["AnimeCard"];
export type AnimeTarget = components["schemas"]["AnimeTarget"];
export type MediaType = MediaSummary["media_type"];
export type Availability = components["schemas"]["Availability"];
export type RequestResponse = components["schemas"]["RequestResponse"];
export type RequestDestination = components["schemas"]["RequestDestination"];
export type RequestOptions = components["schemas"]["RequestOptions"];
export type RequestSelection = Partial<
	Pick<
		components["schemas"]["RequestBody"],
		"is_4k" | "server_id" | "profile_id" | "root_folder" | "seasons"
	>
>;
/** Keyed by `"<media_type>:<id>"`, the shape `POST /availability` returns. */
export type AvailabilityMap = Record<string, Availability>;
export type SignalKind = components["schemas"]["SignalBody"]["kind"];
export type SignalResponse = components["schemas"]["SignalResponse"];
export type ExplainResponse = components["schemas"]["ExplainResponse"];
export type HouseholdMember = components["schemas"]["HouseholdMember"];
export type TasteFlags = components["schemas"]["TasteFlags"];
export type TasteOnboardingSelection =
	components["schemas"]["TasteOnboardingSelection"];
export type TasteOnboardingStateResponse =
	components["schemas"]["TasteOnboardingStateResponse"];
export type TasteOnboardingSubmitResponse =
	components["schemas"]["TasteOnboardingSubmitResponse"];
export type Appearance = components["schemas"]["Appearance"];
export type RuntimeSettings = components["schemas"]["RuntimeSettings"];
export type SettingsResponse = components["schemas"]["SettingsResponse"];
export type RegionOption = components["schemas"]["RegionOption"];
export type RegionsResponse = components["schemas"]["RegionsResponse"];
export type LanguagesResponse = components["schemas"]["LanguagesResponse"];
export type ServiceOption = components["schemas"]["ServiceOption"];
export type ServicesResponse = components["schemas"]["ServicesResponse"];
export type ConnectionTarget = components["schemas"]["ConnectionTarget"];
export type IntegrationsResponse =
	components["schemas"]["IntegrationsResponse"];
export type ConnectionTestResponse =
	components["schemas"]["ConnectionTestResponse"];
export type PlexRouteStatus = components["schemas"]["PlexRouteStatus"];
export type PlexRouteResult = components["schemas"]["PlexRouteResult"];

export class ApiError extends Error {
	readonly status: number;

	constructor(status: number, detail: string) {
		super(detail);
		this.name = "ApiError";
		this.status = status;
	}
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(path, init);
	if (!response.ok) {
		let detail = `Request failed (${response.status})`;
		try {
			const body = (await response.json()) as { detail?: unknown };
			if (typeof body.detail === "string") {
				detail = body.detail;
			}
		} catch {
			// Non-JSON error body: keep the generic message.
		}
		throw new ApiError(response.status, detail);
	}
	if (response.status === 204) {
		return undefined as T;
	}
	return (await response.json()) as T;
}

function postJson<T>(path: string, body?: unknown): Promise<T> {
	return request<T>(path, {
		method: "POST",
		...(body === undefined
			? {}
			: {
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify(body),
				}),
	});
}

function putJson<T>(path: string, body: unknown): Promise<T> {
	return request<T>(path, {
		method: "PUT",
		credentials: "same-origin",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
	});
}

export function getAuthMethods(): Promise<AuthMethods> {
	return request<AuthMethods>("/api/v1/auth/methods");
}

/** null = not signed in — 401 is auth state here, not an error. */
export async function getMe(): Promise<User | null> {
	try {
		return await request<User>("/api/v1/auth/me");
	} catch (error) {
		if (error instanceof ApiError && error.status === 401) {
			return null;
		}
		throw error;
	}
}

export function createPlexPin(): Promise<PinCreateResponse> {
	return postJson<PinCreateResponse>("/api/v1/auth/plex/pin");
}

export function pollPlexPin(pinId: string): Promise<PinPollResponse> {
	// POST + same-origin guard (the backend enforces Sec-Fetch-Site/Origin) closes
	// a login-CSRF that a state-changing GET poll would allow.
	return postJson<PinPollResponse>("/api/v1/auth/plex/pin/poll", {
		pin_id: pinId,
	});
}

export function loginLocal(email: string, password: string): Promise<User> {
	return postJson<User>("/api/v1/auth/local", { email, password });
}

export function loginJellyfin(body: JellyfinCredentials): Promise<User> {
	return postJson<User>("/api/v1/auth/jellyfin", body);
}

export function linkJellyfin(body: JellyfinCredentials): Promise<void> {
	return postJson<void>("/api/v1/account/links/jellyfin", body);
}

export function logout(): Promise<void> {
	return postJson<void>("/api/v1/auth/logout");
}

export function getAccount(): Promise<AccountResponse> {
	return request<AccountResponse>("/api/v1/account");
}
export function createLinkPlexPin(): Promise<PinCreateResponse> {
	return postJson<PinCreateResponse>("/api/v1/account/links/plex/pin");
}
export function pollLinkPlexPin(
	pinId: string,
): Promise<components["schemas"]["LinkPollResponse"]> {
	return postJson("/api/v1/account/links/plex/pin/poll", { pin_id: pinId });
}
export function linkSeerr(body: SeerrLinkBody): Promise<void> {
	return postJson<void>("/api/v1/account/links/seerr", body);
}
export function createTraktDevice(): Promise<TraktDeviceResponse> {
	return postJson("/api/v1/account/links/trakt/device");
}
export function pollTraktDevice(handle: string): Promise<TraktPollResponse> {
	return postJson("/api/v1/account/links/trakt/device/poll", { handle });
}
export function unlinkAccount(
	provider: AccountProvider["provider"],
	deleteHistory: boolean,
): Promise<void> {
	return postJson<void>(`/api/v1/account/links/${provider}/unlink`, {
		delete_history: deleteHistory,
	});
}
export function deleteAccount(confirm: string): Promise<void> {
	return postJson<void>("/api/v1/account/delete", { confirm });
}

export function getHome(): Promise<HomeFeed> {
	return request<HomeFeed>("/api/v1/home");
}

const ANIME_SEASONS = "/api/v1/anime/seasons";

export function getAnimeInventory() {
	return request<AnimeInventory>(ANIME_SEASONS);
}

export function getAnimeSeason({ year, season }: AnimePeriod) {
	return request<components["schemas"]["AnimeListing"]>(
		`${ANIME_SEASONS}/${year}/${season}`,
	);
}

export function matchAnime(
	{ year, season }: AnimePeriod,
	malId: number,
	signal: AbortSignal,
) {
	return request<components["schemas"]["AnimeMatch"]>(
		`${ANIME_SEASONS}/${year}/${season}/${malId}/match`,
		{ signal },
	);
}

export function getRails(cursor: number): Promise<RailsPage> {
	return request<RailsPage>(`/api/v1/rails?cursor=${cursor}`);
}

export function getTitle(type: MediaType, id: number): Promise<MediaDetail> {
	return request<MediaDetail>(`/api/v1/title/${type}/${id}`);
}

export function searchTitles(query: string): Promise<SearchResponse> {
	return request<SearchResponse>(
		`/api/v1/search?q=${encodeURIComponent(query)}`,
	);
}

export function getConfig(): Promise<PublicConfig> {
	return request<PublicConfig>("/api/v1/config");
}

/** Current variant capabilities and permitted advanced destinations. */
export function getDestinations(
	type: MediaType,
	id: number,
): Promise<RequestOptions> {
	return request<RequestOptions>(`/api/v1/${type}/${id}/destinations`);
}

export function getSettings(): Promise<SettingsResponse> {
	return request<SettingsResponse>("/api/v1/settings");
}

export function getIntegrations(): Promise<IntegrationsResponse> {
	return request<IntegrationsResponse>("/api/v1/integrations");
}

export function saveSettings(
	settings: RuntimeSettings,
): Promise<SettingsResponse> {
	return putJson<SettingsResponse>("/api/v1/settings", settings);
}

export function getRegions(): Promise<RegionsResponse> {
	return request<RegionsResponse>("/api/v1/regions");
}

export function getLanguages(): Promise<LanguagesResponse> {
	return request<LanguagesResponse>("/api/v1/languages");
}

export function getServices(region: string): Promise<ServicesResponse> {
	return request<ServicesResponse>(
		`/api/v1/services?region=${encodeURIComponent(region.toUpperCase())}`,
	);
}

export function testConnection(
	target: ConnectionTarget,
): Promise<ConnectionTestResponse> {
	return request<ConnectionTestResponse>("/api/v1/connection-test", {
		method: "POST",
		credentials: "same-origin",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({ target }),
	});
}

/** Batch-hydrate library status for the given titles (SPEC §6). */
export const AVAILABILITY_BATCH_SIZE = 100;

export async function postAvailability(
	items: { media_type: MediaType; id: number }[],
): Promise<AvailabilityMap> {
	const availability: AvailabilityMap = {};
	for (let start = 0; start < items.length; start += AVAILABILITY_BATCH_SIZE) {
		Object.assign(
			availability,
			await postJson<AvailabilityMap>("/api/v1/availability", {
				items: items.slice(start, start + AVAILABILITY_BATCH_SIZE),
			}),
		);
	}
	return availability;
}

export type RequestDestinationOverride = {
	[K in "server_id" | "profile_id" | "root_folder"]: NonNullable<
		RequestSelection[K]
	>;
};

/** Omitted options retain Seerr defaults; 4K is always explicit. */
export function createRequest(
	mediaType: MediaType,
	tmdbId: number,
	selection?: RequestSelection,
): Promise<RequestResponse> {
	return postJson<RequestResponse>("/api/v1/request", {
		media_type: mediaType,
		tmdb_id: tmdbId,
		...selection,
	});
}

/** Record (or retract, for the toggle kinds) an interaction signal (M4). */
export function postSignal(
	mediaType: MediaType,
	tmdbId: number,
	kind: SignalKind,
	retract = false,
): Promise<SignalResponse> {
	return postJson<SignalResponse>("/api/v1/signals", {
		media_type: mediaType,
		tmdb_id: tmdbId,
		kind,
		retract,
	});
}

/** "Why am I seeing this?" — reasons from the caller's own profile. */
export function getExplain(
	type: MediaType,
	id: number,
): Promise<ExplainResponse> {
	return request<ExplainResponse>(
		`/api/v1/recommendations/explain?type=${type}&id=${id}`,
	);
}

/** Wipe the caller's signals + profile and re-seed from Seerr history. */
export function resetRecommendations(): Promise<void> {
	return postJson<void>("/api/v1/recommendations/reset");
}

export function setTasteSource(body: TasteSourceBody): Promise<void> {
	return postJson<void>("/api/v1/account/taste-sources", body);
}

export function clearTasteSource(source: TasteSource): Promise<void> {
	return postJson<void>(`/api/v1/account/taste-sources/${source}/clear`);
}

export function getHouseholdMembers(): Promise<HouseholdMember[]> {
	return request<HouseholdMember[]>(
		"/api/v1/recommendations/household-members",
	);
}

export function createHouseholdBlend(userIds: number[]): Promise<Rail | null> {
	return postJson<Rail | null>("/api/v1/recommendations/household-blend", {
		user_ids: userIds,
	});
}

export function getTasteOnboarding(): Promise<TasteOnboardingStateResponse> {
	return request<TasteOnboardingStateResponse>("/api/v1/taste-onboarding");
}

export function completeTasteOnboarding(
	selections: TasteOnboardingSelection[],
): Promise<TasteOnboardingSubmitResponse> {
	return postJson<TasteOnboardingSubmitResponse>("/api/v1/taste-onboarding", {
		selections,
	});
}
