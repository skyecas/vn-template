// Replay recorded walks through script.js's applyTransition inside a vm
// sandbox and dump every state, for tests/test_parity.py to diff against
// simulator.py (design roadmap P14: mirror-parity tests).
//
// usage: parity_run.mjs <script.js> <story.json> <config.json> <colors.json> <actions.json> <out.json>
// engines: node >= 17, or deno (node:vm compat)
import vm from "node:vm";
import fs from "node:fs";
import path from "node:path";
import process from "node:process";

const [scriptPath, storyPath, configPath, colorsPath, actionsPath, outPath] =
	process.argv.slice(2);
if (!outPath) {
	console.error(
		"usage: parity_run.mjs <script.js> <story.json> <config.json> <colors.json> <actions.json> <out.json]",
	);
	process.exit(2);
}
// keyword -> [r, g, b] as the browser's canvas would serialise it; the test
// precomputes the map from simulator.parse_color so both sides agree on the
// emulation boundary and the contrast math still runs in each runtime
const colorMap = JSON.parse(fs.readFileSync(colorsPath, "utf8"));

// absorb whatever the boot path touches; initStory suspends forever on the
// never-settling fetch below, so only showStatus and the top-level consts run
function element() {
	return {
		style: { setProperty() {}, removeProperty() {} },
		classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
		dataset: {},
		hidden: false,
		textContent: "",
		innerHTML: "",
		className: "",
		alt: "",
		src: "",
		offsetWidth: 0,
		appendChild() {},
		remove() {},
		replaceChildren() {},
		addEventListener() {},
		removeEventListener() {},
		click() {},
		setAttribute() {},
		getAttribute() { return null; },
		removeAttribute() {},
		querySelector() { return null; },
		querySelectorAll() { return []; },
		getBoundingClientRect() {
			return { top: 0, left: 0, right: 0, width: 0, height: 0 };
		},
	};
}

// canvas emulation for parseColor: keywords resolve through colorMap to the
// rgb() form a real canvas reads back, hex passes through untouched
function canvasElement() {
	const el = element();
	let fillStyle = "#000000";
	el.getContext = () => ({
		set fillStyle(value) {
			fillStyle = value;
		},
		get fillStyle() {
			if (fillStyle.startsWith("#")) return fillStyle;
			const rgb = colorMap[fillStyle.toLowerCase()];
			return rgb ? `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})` : fillStyle;
		},
	});
	return el;
}

const documentStub = {
	getElementById: () => element(),
	createElement: (tag) => (tag === "canvas" ? canvasElement() : element()),
	createDocumentFragment: () => element(),
	createTreeWalker: () => ({ nextNode: () => null, currentNode: null }),
	addEventListener() {},
	documentElement: element(),
	body: element(),
	querySelector: () => null,
	querySelectorAll: () => [],
};

const windowStub = {
	addEventListener() {},
	matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }),
	location: { search: "", href: "", reload() {} },
	getComputedStyle: () => ({ opacity: "1" }),
	innerWidth: 1280,
};

const storage = { getItem: () => null, setItem() {}, removeItem() {} };

// top-level `new Audio()` (bgm tracks) is the only media surface the boot
// path touches; playback never happens in a parity walk
class AudioStub {
	constructor(src) {
		this.src = src;
		this.paused = true;
		this.volume = 1;
		this.loop = false;
	}
	play() {
		return Promise.resolve();
	}
	pause() {}
	load() {}
	addEventListener() {}
	removeEventListener() {}
}

// `new Image()` at module scope (scenePic) and in the sprite probe never
// loads in a parity walk, so the stub just swallows the assignment
class ImageStub {
	constructor() {
		this.src = "";
		this.complete = false;
		this.naturalWidth = 0;
		this.naturalHeight = 0;
		this.onload = null;
		this.onerror = null;
	}
	addEventListener() {}
	removeEventListener() {}
	decode() {
		return Promise.resolve();
	}
}

const sandbox = {
	console,
	Audio: AudioStub,
	Image: ImageStub,
	document: documentStub,
	window: windowStub,
	location: windowStub.location,
	navigator: { userAgent: "parity", language: "en" },
	structuredClone,
	URLSearchParams,
	atob: globalThis.atob,
	btoa: globalThis.btoa,
	fetch: () => new Promise(() => {}), // boot waits forever; we set data below
	localStorage: storage,
	sessionStorage: storage,
	setInterval: () => 0,
	clearInterval() {},
	setTimeout: () => 0,
	clearTimeout() {},
	requestAnimationFrame: () => 0,
	cancelAnimationFrame() {},
	getComputedStyle: windowStub.getComputedStyle,
};

const context = vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(scriptPath, "utf8"), context, {
	filename: scriptPath,
});

// top-level `let` bindings are not global-object properties: assign through
// a script in the same context so identifier lookup finds them
const story = JSON.parse(fs.readFileSync(storyPath, "utf8"));
const config = JSON.parse(fs.readFileSync(configPath, "utf8"));
const colours = fs
	.readFileSync(path.join(path.dirname(storyPath), "named_colours"), "utf8")
	.toLowerCase()
	.split("\n")
	.filter(Boolean);
context.__story = story;
context.__config = config;
context.__colours = colours;
vm.runInContext(
	"storyData = __story; config = __config; colours = __colours;",
	context,
);

const walks = JSON.parse(fs.readFileSync(actionsPath, "utf8"));
const result = { states: [], replay: [] };
for (const actions of walks) {
	context.__actions = actions;
	vm.runInContext(
		[
			"globalThis.__stepStates = [];",
			"globalThis.__state = emptyState();",
			"for (const action of __actions) {",
			"    const out = applyTransition(__state, action);",
			"    __state = out.state;",
			"    __stepStates.push(JSON.parse(JSON.stringify(out.state)));",
			"}",
			"globalThis.__replay = computeStepStates(__state);",
		].join("\n"),
		context,
	);
	result.states.push(context.__stepStates);
	result.replay.push(
		JSON.parse(JSON.stringify(context.__replay)),
	);
}

fs.writeFileSync(outPath, JSON.stringify(result));
