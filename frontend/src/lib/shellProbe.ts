// Canonical Vite paths are intentionally a strict subset of HASHED_BUNDLE
// in backend/src/tasterr/main.py.
const bundle = /^\/assets\/[A-Za-z0-9_.-]+-[A-Za-z0-9_-]{8}\.(js|css)$/;
const structure = [
	"html",
	"head",
	"/head",
	"body",
	"div",
	"/div",
	"/body",
	"/html",
];

// Accept only the small Vite shell grammar. Never give response text to a DOM parser.
function shellIdentity(html: string): string | null {
	let next = 0;
	let js: string | undefined;
	let css: string | undefined;
	let rest = html
		.trimStart()
		.replace(/^<!doctype[ \t\r\n\f]+html[ \t\r\n\f]*>/i, "");
	while (rest) {
		rest = rest.trimStart();
		if (!rest) break;
		const comment = /^<!--(?!>|->)(?:[^-]|-(?!-))*-->/.exec(rest);
		if (comment) {
			rest = rest.slice(comment[0].length);
			continue;
		}
		const start = /^<(\/?[a-z]+)/i.exec(rest);
		if (!start) return null;
		const tag = start[1].toLowerCase();
		rest = rest.slice(start[0].length);
		const attrs = new Map<string, string>();
		while (!tag.startsWith("/")) {
			const attr =
				/^[ \t\r\n\f]+([a-z][\w:.-]*)(?:[ \t\r\n\f]*=[ \t\r\n\f]*(?:"([^"<]*)"|'([^'<]*)'|([^\s"'`=<>]+)))?/i.exec(
					rest,
				);
			if (!attr) break;
			const name = attr[1].toLowerCase();
			if (attrs.has(name)) return null;
			attrs.set(name, attr[2] ?? attr[3] ?? attr[4] ?? "");
			rest = rest.slice(attr[0].length);
		}
		const end = /^[ \t\r\n\f]*(\/?)>/.exec(rest);
		if (!end || (end[1] && tag !== "link" && tag !== "meta")) return null;
		rest = rest.slice(end[0].length);
		const id = attrs.get("id");
		if (id?.includes("&") || (id === "root") !== (tag === "div")) return null;
		const expected = structure[next];
		if (tag === expected) {
			next++;
			continue;
		}
		const bodyScript =
			tag === "script" && (expected === "div" || expected === "/body");
		if (expected !== "/head" && !bodyScript) return null;
		switch (tag) {
			case "meta": {
				const directive = attrs.get("http-equiv")?.toLowerCase();
				if (directive !== undefined && directive !== "content-type")
					return null;
				break;
			}
			case "title": {
				const title = /^[^<]*<\/title[ \t\r\n\f]*>/i.exec(rest);
				if (!title) return null;
				rest = rest.slice(title[0].length);
				break;
			}
			case "link": {
				const rel = attrs.get("rel")?.toLowerCase() ?? "";
				if (rel.includes("&")) return null;
				const tokens = rel.match(/[^ \t\r\n\f]+/g);
				if (!tokens?.includes("stylesheet")) break;
				const href = attrs.get("href");
				if (
					css ||
					tokens.length !== 1 ||
					!href ||
					bundle.exec(href)?.[1] !== "css"
				)
					return null;
				css = href;
				break;
			}
			case "script": {
				// Stop at the first HTML end-tag boundary, even for unsupported endings.
				const script = /^([\s\S]*?)<\/script(?=[ \t\r\n\f/>])/i.exec(rest);
				if (!script || script[1].includes("<!--")) return null;
				rest = rest.slice(script[0].length);
				const close = /^[ \t\r\n\f]*>/.exec(rest);
				if (!close) return null;
				rest = rest.slice(close[0].length);
				const type = attrs.get("type") ?? "";
				if (type.includes("&")) return null;
				if (!/^module$/i.test(type)) break;
				const src = attrs.get("src");
				if (js || !src || bundle.exec(src)?.[1] !== "js" || script[1].trim())
					return null;
				js = src;
				break;
			}
			default:
				return null;
		}
	}
	return next === structure.length && js && css ? `${js} ${css}` : null;
}

export function runningIdentity(): string | null {
	return shellIdentity(document.documentElement.outerHTML);
}

export async function probeShell(
	identity: string,
	signal: AbortSignal,
): Promise<"match" | "mismatch" | "unknown"> {
	try {
		if (signal.aborted) return "unknown";
		const response = await fetch("/index.html", {
			method: "GET",
			mode: "same-origin",
			credentials: "same-origin",
			cache: "no-store",
			redirect: "error",
			referrerPolicy: "no-referrer",
			signal,
		});
		const type = response.headers
			.get("content-type")
			?.split(";")[0]
			.trim()
			.toLowerCase();
		if (
			signal.aborted ||
			response.status !== 200 ||
			response.redirected ||
			type !== "text/html" ||
			response.headers.has("content-range") ||
			!response.body
		) {
			void response.body?.cancel().catch(() => undefined);
			return "unknown";
		}
		const reader = response.body.getReader();
		const cancel = () => {
			void reader.cancel().catch(() => undefined);
		};
		signal.addEventListener("abort", cancel);
		try {
			const decoder = new TextDecoder("utf-8", { fatal: true });
			let size = 0;
			let html = "";
			while (true) {
				const { done, value } = await reader.read();
				if (signal.aborted) return "unknown";
				if (done) break;
				size += value.byteLength;
				if (size > 64 * 1024) return "unknown";
				html += decoder.decode(value, { stream: true });
			}
			const deployed = shellIdentity(html + decoder.decode());
			if (!deployed) return "unknown";
			return deployed === identity ? "match" : "mismatch";
		} finally {
			signal.removeEventListener("abort", cancel);
			cancel();
		}
	} catch {
		return "unknown";
	}
}
