import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { probeShell, runningIdentity } from "./shellProbe";

const js = "/assets/index-juuEeDyA.js";
const css = "/assets/index-CaMQtIN_.css";
const entry = `<script type="module" crossorigin src="${js}"></script>`;
const style = `<link rel="stylesheet" crossorigin href="${css}">`;
const root = '<div id="root"></div>';
const shell = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Tasterr</title>
    ${entry}
    ${style}
  </head>
  <body>${root}</body>
</html>`;
const headers = { "Content-Type": "text/html; charset=utf-8" };
const request = vi.fn<typeof fetch>();
let identity: string;

beforeEach(() => {
	vi.stubGlobal("fetch", request);
	const doc = document.implementation.createHTMLDocument();
	doc.documentElement.innerHTML = shell;
	vi.stubGlobal("document", doc);
	identity = runningIdentity() ?? "";
	expect(identity).toBeTruthy();
});

afterEach(() => {
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	request.mockReset();
});

function check(html: string, signal = new AbortController().signal) {
	request.mockResolvedValueOnce(new Response(html, { headers }));
	return probeShell(identity, signal);
}

test("requests only the fixed shell without sending the current route", async () => {
	const { signal } = new AbortController();
	expect(await check(shell, signal)).toBe("match");
	expect(request).toHaveBeenCalledExactlyOnceWith("/index.html", {
		method: "GET",
		mode: "same-origin",
		credentials: "same-origin",
		cache: "no-store",
		redirect: "error",
		referrerPolicy: "no-referrer",
		signal,
	});
});

test.each([
	[js, "/assets/index-Old_1-23.js"],
	[css, "/assets/index-12345678.css"],
])("detects a same-version change or rollback of %s", async (path, other) => {
	const changed = shell.replace(path, other);
	expect(await check(changed)).toBe("mismatch");
	document.documentElement.innerHTML = changed;
	identity = runningIdentity() ?? "";
	expect(identity).toBeTruthy();
	expect(await check(shell)).toBe("mismatch");
});

test.each([
	["module", "module ", js],
	["module", "\tMoDuLe", js],
	["stylesheet", "stylesheet\u00a0", css],
	["stylesheet", "\u000bstylesheet", css],
	["stylesheet", "alternate\fSTYLESHEET", css],
])("rejects ambiguous %s attributes %#", async (name, value, path) => {
	const html = shell.replace(name, value);
	expect(await check(html)).toBe("unknown");
	expect(await check(html.replace(path, path.replace("index", "old")))).toBe(
		"unknown",
	);
	document.documentElement.innerHTML = html;
	expect(runningIdentity()).toBeNull();
});

test("accepts mixed case and HTML whitespace around a stylesheet token", async () => {
	const html = shell
		.replace("module", "MoDuLe")
		.replace("stylesheet", " \tStYlEsHeEt\f\r\n");
	expect(await check(html)).toBe("match");
	expect(await check(html.replace(css, "/assets/index-12345678.css"))).toBe(
		"mismatch",
	);
	document.documentElement.innerHTML = html;
	expect(runningIdentity()).toBe(identity);
});

test("ignores unrelated text and resources without parsing them into a document", async () => {
	const parse = vi.spyOn(DOMParser.prototype, "parseFromString");
	const before = document.documentElement.outerHTML;
	const extra = `<title>Another release</title>
		<meta name="version" content="2.7" />
		<link rel="manifest" href="/app.webmanifest" />
		<link rel="modulepreload" href="/assets/a-00000000.js">
		<link rel="preload" as="style" href="/assets/a-00000000.css">
		<script async src="https://example.invalid/analytics.js"></script>
		<script>document.title = "executed"; const fake = '${style}'</script>
		<!-- ${entry} ${root} -->`;
	expect(await check(shell.replace("<title>Tasterr</title>", extra))).toBe(
		"match",
	);
	expect(document.documentElement.outerHTML).toBe(before);
	expect(parse).not.toHaveBeenCalled();
	expect(request).toHaveBeenCalledTimes(1);
});

test.each([
	[shell, "match"],
	[shell.replace(css, "/assets/index-12345678.css"), "mismatch"],
])("rejects ambiguous head tags %#", async (html, result) => {
	const withHead = (extra: string) => check(html.replace(entry, extra + entry));
	const benign = `<meta name=version content=2.6.1>
		<meta http-equiv=Content-Type content="text/html; charset=utf-8">
		<script\fasync src=https://example.invalid/analytics.js></script\f>`;
	expect(await withHead(benign)).toBe(result);

	for (const end of ["</script/>", "</script\f>", "</script data-x>"]) {
		const classic = `<script>${end}`;
		const foreign = entry.replace(js, `https://example.invalid${js}`);
		expect(await withHead(classic + entry)).toBe("unknown");
		expect(await withHead(classic + foreign)).toBe("unknown");
	}
	for (const extra of [
		"<script></script/>",
		"<script></script data-x>",
		"<meta http-equiv=refresh content=0>",
		"<meta http-equiv=re&#102;resh content=0>",
		"<meta name=version NAME=other>",
		"<meta name=version content=>",
		'<meta name=ver"sion>',
		"<meta name=version=other>",
	]) {
		expect(await withHead(extra)).toBe("unknown");
	}
});

test.each([
	["no root", shell.replace(root, "")],
	["two roots", shell.replace(root, root + root)],
	["base", shell.replace(entry, `<base href="/">${entry}`)],
	["no script", shell.replace(entry, "")],
	["no stylesheet", shell.replace(style, "")],
	["extra module", shell.replace(entry, entry + entry)],
	["extra stylesheet", shell.replace(style, style + style)],
	["inline module", shell.replace(entry, '<script type="module"></script>')],
	["foreign JS", shell.replace(js, `https://example.invalid${js}`)],
	["foreign CSS", shell.replace(css, `//example.invalid${css}`)],
	["dot segments", shell.replace(js, `/assets/..${js}`)],
	["query", shell.replace(css, `${css}?v=1`)],
	["short hash", shell.replace(js, "/assets/index-1234567.js")],
	["wrong extension", shell.replace(js, css)],
	["comment", shell.replace(entry, `<!-- ${entry} -->`)],
	[
		"script text",
		shell.replace(style, `<script>const fake = '${style}'</script>`),
	],
	[
		"interstitial",
		shell.replace(root, `${root}<form><input type="password"></form>`),
	],
	[
		"refresh",
		shell.replace(style, `<meta http-equiv="refresh" content="0">${style}`),
	],
])("rejects both identities with %s", async (_, html) => {
	expect(await check(html)).toBe("unknown");
	document.documentElement.innerHTML = html;
	expect(runningIdentity()).toBeNull();
});

test.each([
	shell.slice(0, -7),
	shell + shell,
	shell.replace("</head>", ""),
	shell.replace("</script>", ""),
	shell.replace(js, `${js}" src="${js}`),
	shell.replace(css, `'${css}`),
	shell.replace(entry, `<template>${entry}</template>`),
	shell.replace(root, `<script>const fake = '${root}'</script>`),
])("rejects partial, malformed or ambiguous text %#", async (html) => {
	expect(await check(html)).toBe("unknown");
});

test("rejects offline, redirected, non-HTML and partial responses", async () => {
	const redirected = new Response(shell, { headers });
	Object.defineProperty(redirected, "redirected", { value: true });
	request.mockRejectedValueOnce(new TypeError("offline"));
	const probe = () => probeShell(identity, new AbortController().signal);
	expect(await probe()).toBe("unknown");
	for (const response of [
		redirected,
		new Response(shell),
		new Response(shell, { headers, status: 206 }),
		new Response(shell, { headers, status: 503 }),
		new Response(shell, {
			headers: { ...headers, "Content-Range": "bytes 0-99/200" },
		}),
		new Response(null, { headers }),
	]) {
		request.mockResolvedValueOnce(response);
		expect(await probe()).toBe("unknown");
	}
});

test("counts decoded bytes across chunks and cancels overflow without waiting for EOF", async () => {
	const padded = shell.padEnd(64 * 1024);
	expect(await check(padded)).toBe("match");
	const cancel = vi.fn();
	const stream = new ReadableStream({
		start(controller) {
			const bytes = new TextEncoder().encode(
				padded.replace("Tasterr", "Tasteré"),
			);
			controller.enqueue(bytes.slice(0, 100));
			controller.enqueue(bytes.slice(100));
		},
		cancel,
	});
	request.mockResolvedValueOnce(new Response(stream, { headers }));
	expect(await probeShell(identity, new AbortController().signal)).toBe(
		"unknown",
	);
	expect(cancel).toHaveBeenCalledOnce();
});

test("a late fetch cannot report a result after cancellation", async () => {
	const controller = new AbortController();
	const result = check(shell, controller.signal);
	controller.abort();
	expect(await result).toBe("unknown");
});

test("the lifecycle deadline cancels an unfinished body even after closing HTML", async () => {
	const cancel = vi.fn();
	const stream = new ReadableStream({
		start(controller) {
			controller.enqueue(new TextEncoder().encode(shell));
		},
		cancel,
	});
	request.mockResolvedValueOnce(new Response(stream, { headers }));
	const controller = new AbortController();
	const result = probeShell(identity, controller.signal);
	await vi.waitFor(() => expect(stream.locked).toBe(true));
	controller.abort();
	expect(await result).toBe("unknown");
	expect(cancel).toHaveBeenCalledOnce();
});
