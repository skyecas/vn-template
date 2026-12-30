// Pure renderer for story.json v2 (docs/design.md 2.2-2.4).
// The state blob is the single source of truth: applyTransition produces a
// new blob, render only ever reads one.

const storyContainer = document.getElementById("story-container");
const weatherCanvas = document.getElementById("weather-canvas");
const effectOverlay = document.getElementById("effect-overlay");
const chapterCardEl = document.getElementById("chapter-card");

let config;
let colours;
let storyData;

// state after entering each path index; the last entry is the live state
let currentState;
let stepStates = [];
// the standing choice-response the `[...]` echo draws (design 4.4): the
// most recent pick at or before the line being drawn; a full pass (from
// step 0) re-derives it, partial passes carry it over from the last draw
let currentResponse = null;

// ---- language (design 4.9) ------------------------------------------------
// presentation only: the code never enters the state blob, the graph or a
// check, so two readers on different languages share one save and one link
let lang = null;

function shippedLangs() {
    return storyData && storyData.i18n ? Object.keys(storyData.i18n) : [];
}

// one formatter for a var's displayed value: lists join, an empty list reads
// "nothing" (4.11) - shared by text substitution and the HUD
function formatVar(value) {
    if (Array.isArray(value)) return value.length ? value.join(", ") : "nothing";
    return String(value);
}

// readable names for display: close_friends -> Close friends, never raw ids
function humanLabel(name) {
    if (!name || name === "neutral") return name;
    return String(name)
        .split("-")
        .map(part => {
            const spaced = part.replace(/_/g, " ");
            return spaced.charAt(0).toUpperCase() + spaced.slice(1);
        })
        .join(" – ");
}

// the same {name} substitution the source line would have had (design 4.9),
// plus dot paths into mood/relationship state: {mood.skye},
// {mood.skye.certainty}, {relationship.skye.nev},
// {relationship.skye.nev.clarity} resolve to classified labels (readable)
// or axis values. Unknown names stay literal, as plain vars always have.
function substLookup(name, vars, state) {
    if (name in vars) return formatVar(vars[name]);
    const st = state || currentState;
    if (!st) return null;
    const parts = name.split(".");
    if (parts[0] === "mood" && parts[1]) {
        if (parts.length === 2) {
            const result = classifyMood(parts[1], st);
            return result.emotion === "neutral" ? parts[1] : humanLabel(result.emotion);
        }
        if (parts.length === 3) {
            const value = Number(st.mood?.[parts[1]]?.[parts[2]]) || 0;
            return formatVar(Math.round(value * 10) / 10);
        }
    }
    if (parts[0] === "relationship" && parts[1] && parts[2]) {
        if (parts.length === 3) {
            const result = classifyRelationship(parts[1], parts[2], st);
            return result.status === "neutral" ? `${parts[1]}-${parts[2]}` : humanLabel(result.status);
        }
        if (parts.length === 4) {
            const value = Number(st.relationship?.[`${parts[1]}.${parts[2]}`]?.[parts[3]]) || 0;
            return formatVar(Math.round(value * 10) / 10);
        }
    }
    return null;
}
function substVars(text, vars, state) {
    return String(text).replace(/\{([\w.]+)\}/g, (whole, name) => {
        const hit = substLookup(name, vars || {}, state);
        return hit === null ? whole : hit;
    });
}

function lookup(key) {
    if (!lang || !storyData || !storyData.i18n) return null;
    const table = storyData.i18n[lang];
    if (!table) return null;
    return table[key] || null;
}

// one-string lookup for choice labels, titles, chapters and message titles;
// {var} fills on both the translated and raw paths (design 4.4)
function t(str, vars) {
    if (!str) return str;
    const hit = lookup(str);
    const filled = vars || (currentState && currentState.vars) || {};
    return substVars(hit === null ? str : hit, filled);
}

// a label as html: translated, vars filled, inline markup rendered and
// scrubbed, with the lock reason appended under it (design 4.4)
function choiceHtml(label, reason, vars) {
    const html = DOMPurify.sanitize(marked.parseInline(t(label, vars)));
    if (!reason) return html;
    const why = DOMPurify.sanitize(marked.parseInline(t(reason, vars)));
    return `${html}<span class="story-lock-reason">${why}</span>`;
}

// the source form of a line: markers stripped, {name} left literal, only the
// branches actually taken - the key the translation table is looked up by
function keyToken(token, ctx, lineIndex) {
    switch (token.t) {
        case "lit": return token.v;
        case "var": return `{${token.name}}`;
        case "if": {
            const branch = evalCond(token.cond, ctx.state) ? token.then : token.else;
            return keyTokens(branch, ctx, lineIndex);
        }
        case "alt": {
            const branch = pickAltBranch(token, ctx.state, ctx.nodeId, ctx.visitNumber, lineIndex);
            return keyTokens(branch, ctx, lineIndex);
        }
        default: return ""; // markers, effects and input emit no visible text
    }
}

function keyTokens(entries, ctx, lineIndex) {
    let key = "";
    for (const entry of entries || []) {
        if (entry.length === 1 && entry[0].t === "if") {
            const branch = evalCond(entry[0].cond, ctx.state) ? entry[0].then : entry[0].else;
            key += keyTokens(branch, ctx, lineIndex);
            continue;
        }
        for (const token of entry) key += keyToken(token, ctx, lineIndex);
    }
    return key;
}

// ?lang= is a shareable link over the reader's stored choice (design 4.9)
function pickLanguage() {
    const langs = shippedLangs();
    if (!langs.length) return null;
    const wanted = new URLSearchParams(window.location.search).get("lang");
    if (wanted && langs.includes(wanted)) return wanted;
    return langs.includes(settings.lang) ? settings.lang : null;
}

function langName(code) {
    try {
        const names = new Intl.DisplayNames([navigator.language || "en"], { type: "language" });
        return names.of(code) || code;
    } catch {
        return code;
    }
}

function setLang(code) {
    const next = code || null;
    if (next === lang) return;
    lang = next;
    settings.lang = lang;
    writeStore(SETTINGS_KEY, settings);
    const url = new URL(window.location);
    if (lang) url.searchParams.set("lang", lang);
    else url.searchParams.delete("lang");
    window.history.replaceState(null, "", url);
    redrawForLanguage();
}

// a language switch repaints the run from its snapshots: no state moves, so
// Back, saves and jump-to-step keep working exactly as they did (design 4.9)
function redrawForLanguage() {
    const state = currentState;
    clearView();
    if (!state || !state.path.length) {
        showTitle();
        refreshHistoryList();
        refreshThreadsList();
        refreshJournalList();
        renderExtras();
        return;
    }
    liveRender = true; // this is still the reader's own run, not a replay
    stepStates = computeStepStates(state);
    currentState = stepStates[stepStates.length - 1] || state;
    updateBackButton();
    // a repaint is not a walk: the language redraw re-draws the chapter
    // the reader is already sitting in, so it never announces it (4.27)
    renderForward(0, false, false)
        .then(() => {
            refreshHistoryList();
            refreshThreadsList();
            refreshJournalList();
            renderExtras();
        })
        .catch(e => error(e.message));
}

// ---- state blob (design 2.2) ---------------------------------------------
const MAX_STRING = 500; // URL bloat guard for string vars

function emptyState() {
    return {
        v: 2,
        path: [],
        variants: [],
        vars: {},
        visits: {},
        used: [],
        rng: { seed: 0, n: 0 },
        call: [],
        resume: [],
        inline: [],
        picks: [],
        anchors: [],
        threads: {},
        // persistent content gates (4.3): a fresh state takes this reader's
        // own unlocks - blobs can never supply them (sanitizeState rebuilds)
        unlocks: { ...(loadMeta().unlocks || {}) },
        povColours: {},
        later: [],
        pushed: [],
        popped: [],
        // mood & relationship system: nested objects for dot notation
        mood: {},
        relationship: {},
        lastDayNode: null,
        threadDays: {},
        flagTimers: {},
        decayMods: {},
        lastDayNode: null,
    };
}

// a shared link can be stale or hand edited, never trust its shape; v must
// equal 2 or the state is refused (old v1 URLs are not migrated)
function sanitizeState(state) {
    if (!state || typeof state !== "object" || Array.isArray(state)) return emptyState();
    if (state.v !== 2) return emptyState();

    const path = [];
    if (Array.isArray(state.path)) {
        for (const node of state.path) {
            if (typeof node !== "string") break;
            path.push(node);
        }
    }

    const variants = Array.isArray(state.variants)
        ? state.variants.slice(0, path.length).map(v => (Number.isInteger(v) && v >= 0 ? v : null))
        : [];

    const vars = {};
    if (state.vars && typeof state.vars === "object" && !Array.isArray(state.vars)) {
        for (const [key, value] of Object.entries(state.vars)) {
            if (typeof key !== "string") continue;
            if (typeof value === "number" && isFinite(value)) vars[key] = value;
            else if (typeof value === "boolean") vars[key] = value;
            else if (typeof value === "string") vars[key] = value.slice(0, MAX_STRING);
            else if (Array.isArray(value)) {
                // a list survives only as flat string/number atoms (4.11)
                if (
                    value.every(
                        item =>
                            typeof item === "string" ||
                            (typeof item === "number" && isFinite(item))
                    )
                ) {
                    vars[key] = value.map(item =>
                        typeof item === "number" ? String(item) : item.slice(0, MAX_STRING)
                    );
                }
            }
        }
    }

    const visits = {};
    if (state.visits && typeof state.visits === "object" && !Array.isArray(state.visits)) {
        for (const [key, value] of Object.entries(state.visits)) {
            if (typeof key === "string" && Number.isInteger(value) && value > 0) visits[key] = value;
        }
    }

    const used = Array.isArray(state.used) ? state.used.filter(u => typeof u === "string") : [];

    const rng = { seed: 0, n: 0 };
    if (state.rng && typeof state.rng === "object") {
        if (Number.isInteger(state.rng.seed)) rng.seed = state.rng.seed;
        if (Number.isInteger(state.rng.n) && state.rng.n >= 0) rng.n = state.rng.n;
    }

    // a stack record is {id, variant} (design 1.9); anything else is stale
    const call = [];
    if (Array.isArray(state.call)) {
        for (const record of state.call) {
            if (record && typeof record === "object" && typeof record.id === "string") {
                const variant =
                    Number.isInteger(record.variant) && record.variant >= 0
                        ? record.variant
                        : null;
                call.push({ id: record.id, variant });
            }
        }
    }

    // resume is a boolean array parallel to path; links from before tunnels
    // simply have no resume steps
    const resume = path.map((_, i) => Array.isArray(state.resume) && state.resume[i] === true);

    // inline picks are parallel to path too: entry i lists the {b, c}
    // records fired during step i (design 2.2); anything malformed drops out
    const inline = path.map((_, i) => {
        const records = Array.isArray(state.inline) ? state.inline[i] : null;
        if (!Array.isArray(records)) return null;
        const kept = records
            .filter(
                r =>
                    r &&
                    typeof r === "object" &&
                    Number.isInteger(r.b) &&
                    r.b >= 0 &&
                    Number.isInteger(r.c) &&
                    r.c >= 0
            )
            .map(r => ({ b: r.b, c: r.c }));
        return kept.length ? kept : null;
    });

    // entry i is the /anchor step i's display starts at (null = the top)
    const anchors = path.map((_, i) => {
        const name = Array.isArray(state.anchors) ? state.anchors[i] : null;
        return typeof name === "string" && name ? name.slice(0, 64) : null;
    });

    // entry i is the choice index that entered step i, in the leaving
    // node's variant (null = no pick; the echo reads it, design 4.4);
    // stale indices drop out like every other field
    const picks = path.map((_, i) => {
        const pick = Array.isArray(state.picks) ? state.picks[i] : null;
        return Number.isInteger(pick) && pick >= 0 ? pick : null;
    });

    const povColours = {};
    if (state.povColours && typeof state.povColours === "object" && !Array.isArray(state.povColours)) {
        for (const [key, value] of Object.entries(state.povColours)) {
            if (typeof key === "string" && typeof value === "string") povColours[key] = value;
        }
    }

    // plot threads (1.11): {name: {n, done}}; anything malformed drops out
    const threads = {};
    if (state.threads && typeof state.threads === "object" && !Array.isArray(state.threads)) {
        for (const [key, value] of Object.entries(state.threads)) {
            if (typeof key !== "string") continue;
            if (
                value &&
                typeof value === "object" &&
                !Array.isArray(value) &&
                Number.isInteger(value.n) &&
                value.n >= 0 &&
                typeof value.done === "boolean"
            ) {
                threads[key] = { n: value.n, done: value.done };
            }
        }
    }

    // the pending effect queue (4.15): [{n, fx}] with n turns left; anything
    // malformed drops out, so a hand-edited queue degrades to a shorter one
    const later = [];
    if (Array.isArray(state.later)) {
        for (const entry of state.later) {
            if (
                entry &&
                typeof entry === "object" &&
                Number.isInteger(entry.n) &&
                entry.n >= 1 &&
                entry.fx &&
                typeof entry.fx === "object" &&
                typeof entry.fx.op === "string"
            ) {
                later.push({ n: entry.n, fx: entry.fx });
            }
        }
    }

    // persistent content gates (4.3): never taken from a blob - a shared
    // link or a save cannot hand over gates - only this reader's own meta
    const unlocks = { ...(loadMeta().unlocks || {}) };

    // mood & relationship: nested objects with numeric axis values
    const mood = {};
    if (state.mood && typeof state.mood === "object" && !Array.isArray(state.mood)) {
        for (const [char, axes] of Object.entries(state.mood)) {
            if (typeof char !== "string" || !axes || typeof axes !== "object" || Array.isArray(axes)) continue;
            const cleanAxes = {};
            for (const [axis, value] of Object.entries(axes)) {
                if (typeof axis === "string" && typeof value === "number" && isFinite(value)) {
                    cleanAxes[axis] = value;
                }
            }
            if (Object.keys(cleanAxes).length > 0) mood[char] = cleanAxes;
        }
    }

    const relationship = {};
    if (state.relationship && typeof state.relationship === "object" && !Array.isArray(state.relationship)) {
        for (const [key, axes] of Object.entries(state.relationship)) {
            if (typeof key !== "string" || !axes || typeof axes !== "object" || Array.isArray(axes)) continue;
            const cleanAxes = {};
            for (const [axis, value] of Object.entries(axes)) {
                if (typeof axis === "string" && typeof value === "number" && isFinite(value)) {
                    cleanAxes[axis] = value;
                }
            }
            if (Object.keys(cleanAxes).length > 0) relationship[key] = cleanAxes;
        }
    }

    const lastDayNode = typeof state.lastDayNode === "string" ? state.lastDayNode : null;
    const threadDays = {};
    if (state.threadDays && typeof state.threadDays === "object" && !Array.isArray(state.threadDays)) {
        for (const [k, v] of Object.entries(state.threadDays)) {
            if (Number.isInteger(v) && v >= 0) threadDays[k] = v;
        }
    }
    const flagTimers = {};
    if (state.flagTimers && typeof state.flagTimers === "object" && !Array.isArray(state.flagTimers)) {
        for (const [k, v] of Object.entries(state.flagTimers)) {
            if (Number.isInteger(v) && v > 0) flagTimers[k] = v;
        }
    }
    const decayMods = {};
    if (state.decayMods && typeof state.decayMods === "object" && !Array.isArray(state.decayMods)) {
        for (const [k, v] of Object.entries(state.decayMods)) {
            if (v && typeof v === "object" && typeof v.mult === "number") {
                decayMods[k] = { mult: v.mult, days: Number.isInteger(v.days) ? v.days : null };
            }
        }
    }
    return { v: 2, path, variants, vars, visits, used, rng, call, resume, inline, picks, anchors, threads, povColours, later, unlocks, mood, relationship, lastDayNode, decayMods, threadDays, flagTimers };
}

// UTF-8 safe base64: string vars can hold any characters
function encodeState(state) {
    const bytes = new TextEncoder().encode(JSON.stringify(state));
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return btoa(binary);
}

function decodeState(encoded) {
    const binary = atob(encoded);
    const bytes = Uint8Array.from(binary, ch => ch.charCodeAt(0));
    return JSON.parse(new TextDecoder().decode(bytes));
}

function loadStateFromURL() {
    const params = new URLSearchParams(window.location.search);
    const encodedState = params.get("state");
    if (!encodedState) return emptyState();
    try {
        return sanitizeState(decodeState(encodedState));
    } catch {
        return emptyState();
    }
}

function saveStateToURL(state) {
    const url = new URL(window.location);
    url.searchParams.set("state", encodeState(state));
    // push, not replace: the reader expects the browser Back button to undo
    // the choice they just made
    window.history.pushState(null, "", url);
    updateBackButton();
    writeAutosave(state);
}

// Share (design 4.5): the URL already tracks every transition; rewrite it in
// place for good measure, then hand the exact run to the clipboard
function sharePermalink() {
    if (!storyData || !currentState || !currentState.path.length) {
        showToast("Nothing to share yet");
        return;
    }
    const url = new URL(window.location);
    url.searchParams.set("state", encodeState(currentState));
    window.history.replaceState(null, "", url);
    const link = url.toString();
    const report = ok => showToast(ok ? "Link copied" : "Link is in the address bar");
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(link).then(
            () => report(true),
            () => report(legacyCopy(link))
        );
    } else {
        report(legacyCopy(link));
    }
}

// clipboard without permission: a hidden textarea is the last resort
function legacyCopy(text) {
    try {
        const area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        area.remove();
        return ok;
    } catch {
        return false;
    }
}

// ---- seeded rng (design 2.2) ---------------------------------------------
// one counter drives variant picks, pov colours and dice rolls, so a save or
// a shared link reproduces the same story

function rngValue(state) {
    state.rng.n += 1;
    let x = (state.rng.seed ^ Math.imul(state.rng.n, 0x9e3779b9)) >>> 0;
    x = Math.imul(x ^ (x >>> 16), 0x85ebca6b) >>> 0;
    x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35) >>> 0;
    return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
}

function newSeed() {
    return Math.floor(Math.random() * 0x7fffffff);
}

function hash32(...parts) {
    let h = 0x811c9dc5;
    for (const part of parts) {
        const text = String(part);
        for (let i = 0; i < text.length; i++) {
            h ^= text.charCodeAt(i);
            h = Math.imul(h, 0x01000193);
        }
        h ^= 0xff;
        h = Math.imul(h, 0x01000193);
    }
    return h >>> 0;
}

// deterministic permutation: same seed and line always shuffle the same way
function shuffleOrder(seed, nodeId, lineIndex, length) {
    const order = Array.from({ length }, (_, i) => i);
    order.sort((a, b) => hash32(seed, nodeId, lineIndex, a) - hash32(seed, nodeId, lineIndex, b));
    return order;
}

// ---- conditions (design 1.4): one evaluator, four levels -------------------

// one arithmetic operand (4.16): JS Number semantics, 0 for the rest. Arrays
// and other objects read 0 here on purpose - Number([5]) would be 5, while
// the Python side reads None as 0
function mathNum(value) {
    if (typeof value === "number") return Number.isFinite(value) ? value : 0;
    if (typeof value === "boolean") return value ? 1 : 0;
    if (typeof value === "string") {
        const number = Number(value);
        return Number.isFinite(number) ? number : 0;
    }
    return 0;
}

function mathOperand(operand, state) {
    if (typeof operand === "number" || typeof operand === "boolean") return mathNum(operand);
    if (typeof operand === "string") return mathNum(state.vars[operand] ?? 0);
    if (operand && typeof operand === "object") return mathNum(evalCond(operand, state));
    return 0;
}

function evalMath(node, state) {
    const lhs = mathOperand(node.lhs, state);
    const rhs = mathOperand(node.rhs, state);
    let total;
    switch (node.fn) {
        case "+": total = lhs + rhs; break;
        case "-": total = lhs - rhs; break;
        case "*": total = lhs * rhs; break;
        default:
            // a zero divisor reads 0 (4.16); Python guards the same two cases
            total = rhs === 0 ? 0 : lhs / rhs;
            break;
    }
    return Number.isFinite(total) ? total : 0;
}

function evalCond(cond, state) {
    if (!cond) return true;
    switch (cond.op) {
        case "truth": {
            const value = state.vars[cond.name];
            // an empty list is false, unlike bare JS (4.11)
            return Array.isArray(value) ? value.length > 0 : Boolean(value);
        }
        case "not":
            return !evalCond(cond.arg, state);
        case "and":
            return cond.args.every(arg => evalCond(arg, state));
        case "or":
            return cond.args.some(arg => evalCond(arg, state));
        case "cmp": {
            if (cond.cmp === "has" || cond.cmp === "hasnt") {
                // the atom side is a literal; an unset/non-list name holds nothing
                const raw = typeof cond.lhs === "string" ? state.vars[cond.lhs] : null;
                const list = Array.isArray(raw) ? raw : [];
                const item = cond.rhs && typeof cond.rhs === "object" && "str" in cond.rhs
                    ? cond.rhs.str
                    : cond.rhs;
                const hit = typeof item === "string" && list.includes(item);
                return cond.cmp === "has" ? hit : !hit;
            }
            const lhs = condSide(cond.lhs, state);
            const rhs = condSide(cond.rhs, state);
            switch (cond.cmp) {
                case ">=": return lhs >= rhs;
                case "<=": return lhs <= rhs;
                case ">": return lhs > rhs;
                case "<": return lhs < rhs;
                case "==": return lhs === rhs;
                case "!=": return lhs !== rhs;
            }
            return false;
        }
        case "size": {
            const value = state.vars[cond.name];
            return Array.isArray(value) ? value.length : 0;
        }
        case "meta_var":
            return Number(loadMeta().vars?.[cond.name]) || 0;
        case "visits":
            return state.visits[cond.id] || 0;
        case "thread": {
            const thread = state.threads[cond.id];
            return thread ? thread.n : 0;
        }
        case "thread_open":
            return Boolean(state.threads[cond.id]);
        case "thread_done": {
            const thread = state.threads[cond.id];
            return Boolean(thread && thread.done);
        }
        case "from_node":
            return (
                state.path.length > 1 &&
                state.path[state.path.length - 2] === cond.id
            );
        case "unlocked":
            // run state, not meta: the walk and simulator.py must agree on
            // visibility; meta only ever seeds state.unlocks (4.3)
            return Boolean(state.unlocks && state.unlocks[cond.id]);
        case "count": {
            const hits = cond.args.filter(arg => evalCond(arg, state)).length;
            return hits >= cond.min && (cond.max === null || hits <= cond.max);
        }
        case "math":
            return evalMath(cond, state);
        case "mood_near": {
            const result = classifyMood(cond.char, state);
            return result.emotion === cond.emotion && result.gradation >= (cond.threshold || 0.6);
        }
        case "rel_near": {
            const result = classifyRelationship(cond.a, cond.b, state);
            const threshold = cond.threshold || 0.6;
            if (result.status === cond.status || result.label === cond.status) {
                return result.gradation >= threshold;
            }
            const quality = (result.qualities || []).find(q => q.name === cond.status);
            return Boolean(quality) && quality.gradation >= threshold;
        }
        case "mood_axis": {
            const mood = state.mood?.[cond.char] || {};
            return Number(mood[cond.axis]) || 0;
        }
        case "rel_axis": {
            const rel = state.relationship?.[`${cond.a}.${cond.b}`] || {};
            return Number(rel[cond.axis]) || 0;
        }
        default:
            return false; // "bad" never renders: condition_syntax fails the build
    }
}

// plain string = var reference, {"str": ...} = literal, visits() = a number
function condSide(side, state) {
    if (typeof side === "number" || typeof side === "boolean") return side;
    if (typeof side === "string") return state.vars[side] ?? 0;
    if (side && typeof side === "object" && "str" in side) return side.str;
    return evalCond(side, state);
}

// ---- effects (design 1.5): the only writer of state ------------------------

function applyEffect(effect, state) {
    // design 4.15: an effect carrying `after` is scheduled, not applied; the
    // tick strips the delay before it ever comes back here, so a fired effect
    // can never re-queue itself
    if (Number.isInteger(effect.after) && effect.after > 0) {
        const { after, ...fx } = effect;
        state.later.push({ n: after, fx });
        return;
    }
    // conditional effects (`if(<cond>) <effect>`): evaluated at
    // application time, so delayed conditionals fire on their merits
    if (effect.if && !evalCond(effect.if, state)) return;
    switch (effect.op) {
        case "set":
            state.vars[effect.name] = true;
            break;
        case "clear":
            delete state.vars[effect.name];
            break;
        case "later_clear":
            // /after clear: wipe everything still pending (4.15)
            state.later = [];
            break;
        case "assign": {
            // an expression val reads the state before writing (4.16)
            const val = effect.val && typeof effect.val === "object" && effect.val.op === "math"
                ? evalMath(effect.val, state)
                : effect.val;
            // a list val is copied: story.json must never be mutated in place
            state.vars[effect.name] = Array.isArray(val) ? val.slice() : val;
            break;
        }
        case "append": {
            const base = Array.isArray(state.vars[effect.name]) ? state.vars[effect.name] : [];
            const list = base.slice();
            if (!list.includes(effect.item)) list.push(effect.item); // unique items
            state.vars[effect.name] = list;
            break;
        }
        case "remove": {
            const base = Array.isArray(state.vars[effect.name]) ? state.vars[effect.name] : [];
            state.vars[effect.name] = base.filter(item => item !== effect.item);
            break;
        }
        case "add":
            state.vars[effect.name] = (Number(state.vars[effect.name]) || 0) + effect.val;
            break;
        case "fair": {
            // bounded stat: same base as add, then clamped into 0..100 (4.10)
            const total = (Number(state.vars[effect.name]) || 0) + effect.val;
            state.vars[effect.name] = Math.max(0, Math.min(100, total));
            break;
        }
        case "roll": {
            const [count, sides, modifier] = effect.dice;
            let total = modifier;
            for (let i = 0; i < count; i++) total += 1 + Math.floor(rngValue(state) * sides);
            state.vars[effect.var] = total;
            break;
        }
        case "unlock":
            // the gate lives in state so the walk and its mirror agree; meta
            // is outside the state blob and queued for the live path only,
            // replay recomputes effects without granting (design 4.3)
            state.unlocks[effect.id] = true;
            if (!replayingMeta) pendingUnlocks.push(effect.id);
            break;
        case "thread_open":
            // plot threads (1.11): open is idempotent, done is terminal
            if (!state.threads[effect.name]) {
                state.threads[effect.name] = { n: 0, done: false };
            }
            if (!state.threadDays) state.threadDays = {};
            state.threadDays[effect.name] = 0;
            break;
        case "thread_beat": {
            if (!state.threadDays) state.threadDays = {};
            state.threadDays[effect.name] = 0;
            const thread =
                state.threads[effect.name] ||
                (state.threads[effect.name] = { n: 0, done: false });
            if (!thread.done) thread.n += effect.val;
            break;
        }
        case "thread_done":
            if (!state.threads[effect.name]) {
                state.threads[effect.name] = { n: 0, done: false };
            }
            state.threads[effect.name].done = true;
            break;
        case "push_choice":
            if (!state.pushed.includes(effect.id)) state.pushed.push(effect.id);
            state.popped = state.popped.filter(id => id !== effect.id);
            break;
        case "pop_choice":
            if (!state.popped.includes(effect.id)) state.popped.push(effect.id);
            state.pushed = state.pushed.filter(id => id !== effect.id);
            break;
        case "decay_reset": {
            state.decayMods = {};
            state.lastDayNode = null;
            break;
        }
        case "flag_temp": {
            state.vars[effect.name] = true;
            if (!state.flagTimers) state.flagTimers = {};
            state.flagTimers[effect.name] = effect.days;
            break;
        }
        case "decay_mod_var": {
            if (!state.decayMods) state.decayMods = {};
            const key = "var:" + effect.var;
            if (effect.mult === null || effect.mult === undefined) delete state.decayMods[key];
            else state.decayMods[key] = { mult: effect.mult, days: Number.isInteger(effect.days) ? effect.days : null };
            break;
        }
        case "meta_add": {
            const meta = loadMeta();
            meta.vars = meta.vars || {};
            meta.vars[effect.name] = (Number(meta.vars[effect.name]) || 0) + effect.val;
            metaCache = meta;
            saveMeta();
            break;
        }
        case "decay_mod": {
            if (!state.decayMods) state.decayMods = {};
            const key = effect.char + "." + effect.axis;
            if (effect.mult === null || effect.mult === undefined) delete state.decayMods[key];
            else state.decayMods[key] = { mult: effect.mult, days: Number.isInteger(effect.days) ? effect.days : null };
            break;
        }
        case "decay_mod_rel": {
            if (!state.decayMods) state.decayMods = {};
            const key = effect.a + "." + effect.b + "." + effect.axis;
            if (effect.mult === null || effect.mult === undefined) delete state.decayMods[key];
            else state.decayMods[key] = { mult: effect.mult, days: Number.isInteger(effect.days) ? effect.days : null };
            break;
        }
        case "mood_set": {
            const emotion = config.mood?.emotions?.[effect.emotion];
            if (!emotion) break;
            if (!state.mood[effect.char]) state.mood[effect.char] = {};
            const axes = config.mood?.axes || [];
            emotion.centroid.forEach((val, i) => {
                if (axes[i]) state.mood[effect.char][axes[i]] = val;
            });
            break;
        }
        case "mood_delta": {
            const emotion = config.mood?.emotions?.[effect.emotion];
            if (!emotion?.centroid) break;
            if (!state.mood[effect.char]) state.mood[effect.char] = {};
            const axes = config.mood?.axes || [];
            const step = config.mood?.step || 0.3;
            emotion.centroid.forEach((target, i) => {
                if (!axes[i]) return;
                const current = Number(state.mood[effect.char][axes[i]]) || 0;
                state.mood[effect.char][axes[i]] = current + (target - current) * step;
            });
            break;
        }
        case "mood_axis": {
            // signed body syntax (/mood skye valence -2) adjusts; the
            // absolute-set form is mood_axis_set (frontmatter maps)
            if (!state.mood[effect.char]) state.mood[effect.char] = {};
            state.mood[effect.char][effect.axis] = Math.max(-10, Math.min(10, (Number(state.mood[effect.char][effect.axis]) || 0) + effect.val));
            break;
        }
        case "rel_set": {
            const status = config.relationship?.statuses?.[effect.status];
            if (!status) break;
            const key = `${effect.a}.${effect.b}`;
            if (!state.relationship[key]) state.relationship[key] = {};
            const axes = config.relationship?.axes || [];
            status.centroid.forEach((val, i) => {
                if (axes[i]) state.relationship[key][axes[i]] = val;
            });
            break;
        }
        case "rel_delta": {
            const status = config.relationship?.statuses?.[effect.status];
            if (!status?.centroid) break;
            const key = `${effect.a}.${effect.b}`;
            if (!state.relationship[key]) state.relationship[key] = {};
            const axes = config.relationship?.axes || [];
            const step = config.relationship?.step || 0.3;
            status.centroid.forEach((target, i) => {
                if (!axes[i]) return;
                const current = Number(state.relationship[key][axes[i]]) || 0;
                state.relationship[key][axes[i]] = current + (target - current) * step;
            });
            break;
        }
        case "rel_axis": {
            // signed body syntax (/rel skye nev power -2) adjusts; the
            // absolute-set form is rel_axis_set (frontmatter maps)
            const key = `${effect.a}.${effect.b}`;
            if (!state.relationship[key]) state.relationship[key] = {};
            state.relationship[key][effect.axis] = Math.max(-10, Math.min(10, (Number(state.relationship[key][effect.axis]) || 0) + effect.val));
            break;
        }
        case "mood_axis_set": {
            if (!state.mood[effect.char]) state.mood[effect.char] = {};
            state.mood[effect.char][effect.axis] = Math.max(-10, Math.min(10, effect.val));
            break;
        }
        case "mood_axis_add": {
            if (!state.mood[effect.char]) state.mood[effect.char] = {};
            state.mood[effect.char][effect.axis] = Math.max(-10, Math.min(10, (Number(state.mood[effect.char][effect.axis]) || 0) + effect.val));
            break;
        }
        case "rel_axis_set": {
            const key = `${effect.a}.${effect.b}`;
            if (!state.relationship[key]) state.relationship[key] = {};
            state.relationship[key][effect.axis] = Math.max(-10, Math.min(10, effect.val));
            break;
        }
        case "rel_axis_add": {
            const key = `${effect.a}.${effect.b}`;
            if (!state.relationship[key]) state.relationship[key] = {};
            state.relationship[key][effect.axis] = Math.max(-10, Math.min(10, (Number(state.relationship[key][effect.axis]) || 0) + effect.val));
            break;
        }
    }
}

// ---- mood & relationship classification ------------------------------------

function getMoodAxes(char, state) {
    const mood = state.mood?.[char] || {};
    const axes = config.mood?.axes || [];
    return axes.map(axis => Number(mood[axis]) || 0);
}

function getRelationshipAxes(a, b, state) {
    const rel = state.relationship?.[`${a}.${b}`] || {};
    const axes = config.relationship?.axes || [];
    return axes.map(axis => Number(rel[axis]) || 0);
}

function distanceToCentroid(axes, centroid) {
    let sum = 0;
    for (let i = 0; i < axes.length; i++) {
        sum += Math.pow(axes[i] - (centroid[i] || 0), 2);
    }
    return Math.sqrt(sum);
}

function classifyMood(char, state) {
    const axes = getMoodAxes(char, state);
    const emotions = config.mood?.emotions || {};
    const threshold = config.mood?.threshold || 15;
    
    const distances = Object.entries(emotions).map(([name, data]) => ({
        name,
        distance: distanceToCentroid(axes, data.centroid),
        emoji: data.emoji || "😐",
    })).sort((a, b) => a.distance - b.distance);
    
    if (!distances.length || distances[0].distance > threshold) {
        return { emotion: "neutral", gradation: 0, emoji: "😐", blend: null };
    }
    
    const primary = distances[0];
    const gradation = Math.max(0, 1 - primary.distance / threshold);
    
    // check for blend
    if (distances.length > 1 && distances[1].distance < threshold) {
        const secondary = distances[1];
        const w1 = 1 - primary.distance / threshold;
        const w2 = 1 - secondary.distance / threshold;
        const total = w1 + w2;
        const ratio1 = w1 / total;
        const ratio2 = w2 / total;
        
        if (ratio1 <= 0.6 && ratio2 <= 0.6) {
            return {
                emotion: `${primary.name}-${secondary.name}`,
                gradation: Math.max(ratio1, ratio2),
                emoji: primary.emoji,
                blend: { [primary.name]: ratio1, [secondary.name]: ratio2 },
            };
        }
    }
    
    return { emotion: primary.name, gradation, emoji: primary.emoji, blend: null };
}

function classifyRelationship(a, b, state) {
    const axes = getRelationshipAxes(a, b, state);
    const statuses = config.relationship?.statuses || {};
    const threshold = config.relationship?.threshold || 15;

    // two tiers (label gates): identity statuses are what a pair is
    // *called* (close_friends, lovers, married...) and may declare
    // `requires: [flags]` - a label a relationship has not earned by
    // event (the naming talk, the wedding) cannot be worn however warm
    // the axes run. Quality statuses (distant, volatile, complicated,
    // equal) are ungated descriptions of how things currently stand and
    // can coexist with any identity: lovers and distant at once.
    const labelUnlocked = data =>
        !data.requires || data.requires.every(flag => state.vars && state.vars[flag]);
    const entries = Object.entries(statuses).map(([name, data]) => ({
        name,
        kind: data.kind === "quality" ? "quality" : "identity",
        unlocked: labelUnlocked(data),
        distance: distanceToCentroid(axes, data.centroid),
        centroid: data.centroid,
        emoji: data.emoji || "❓",
    }));
    const distances = entries
        .filter(entry => entry.kind === "identity" && entry.unlocked)
        .sort((x, y) => x.distance - y.distance);
    // a quality only displays when genuinely near (gradation >= 0.6) and
    // not a near-duplicate of the displayed identity's centroid (equal
    // sits 1.4 from close_friends: saying both says nothing)
    const primaryCentroid = distances.length ? distances[0].centroid : null;
    const qualities = entries
        .filter(entry =>
            entry.kind === "quality" &&
            entry.distance <= threshold * 0.4 &&
            (!primaryCentroid || distanceToCentroid(entry.centroid, primaryCentroid) > 2))
        .sort((x, y) => x.distance - y.distance)
        .slice(0, 2)
        .map(entry => ({
            name: entry.name,
            emoji: entry.emoji,
            gradation: Math.max(0, 1 - entry.distance / threshold),
        }));

    if (!distances.length || distances[0].distance > threshold) {
        return { status: "neutral", label: "neutral", gradation: 0, emoji: "❓", blend: null, qualities };
    }

    const primary = distances[0];
    const gradation = Math.max(0, 1 - primary.distance / threshold);

    // check for blend, within unlocked identities only, and only on a
    // close call: sitting exactly on the primary centroid must not
    // blend into whatever happens to be second-nearest
    if (distances.length > 1 && distances[1].distance < threshold &&
        distances[1].distance - primary.distance < 2) {
        const secondary = distances[1];
        const w1 = 1 - primary.distance / threshold;
        const w2 = 1 - secondary.distance / threshold;
        const total = w1 + w2;
        const ratio1 = w1 / total;
        const ratio2 = w2 / total;

        if (ratio1 <= 0.6 && ratio2 <= 0.6) {
            return {
                status: `${primary.name}-${secondary.name}`,
                label: primary.name,
                gradation: Math.max(ratio1, ratio2),
                emoji: primary.emoji,
                blend: { [primary.name]: ratio1, [secondary.name]: ratio2 },
                qualities,
            };
        }
    }

    return { status: primary.name, label: primary.name, gradation, emoji: primary.emoji, blend: null, qualities };
}

// ---- pov colours -----------------------------------------------------------

// find the canonically cased key for a pov, so "You" and "you" share a colour
function povKey(pov, existing) {
    if (!pov || !config.povCaseInsensitive) return pov;
    const match = Object.keys(existing).find(key => key.toLowerCase() === pov.toLowerCase());
    return match || pov;
}

function assignPovColour(state, pov, partpov) {
    if (!pov) return;
    const key = povKey(pov, state.povColours);
    if (state.povColours[key]) return;

    const used = Object.values(state.povColours);
    let pool = colours.filter(col => !used.includes(col));
    if (!pool.length) pool = colours;

    const partkey = partpov ? povKey(partpov, state.povColours) : null;
    if (partkey && state.povColours[partkey]) {
        const contrasting = pool.filter(col => contrast(col, state.povColours[partkey]) >= 10);
        if (contrasting.length) pool = contrasting;
    }

    state.povColours[key] = pool[Math.floor(rngValue(state) * pool.length)];
}

// a pov the transition walk never saw (stale link) still needs a colour;
// hash-picked so the same name always lands on the same one, with no mutation
function povColourFor(state, pov) {
    const key = povKey(pov, state.povColours);
    if (state.povColours[key]) return state.povColours[key];
    if (config.povColours) {
        const configured = povKey(pov, config.povColours);
        if (config.povColours[configured]) return config.povColours[configured];
    }
    return colours[hash32(key) % colours.length];
}

// ---- alt branches (design 1.6) --------------------------------------------
// seq keys off the visit number, cycle wraps, shuffle permutes without a
// repeat until exhausted; all pure functions of the state blob

function pickAltBranch(token, state, nodeId, visitNumber, lineIndex) {
    const branches = token.branches;
    if (!branches.length) return [];
    let index;
    if (token.mode === "cycle") {
        index = visitNumber % branches.length;
    } else if (token.mode === "shuffle") {
        const order = shuffleOrder(state.rng.seed, nodeId, lineIndex, branches.length);
        index = order[visitNumber % branches.length];
    } else {
        index = Math.min(visitNumber, branches.length - 1);
    }
    return branches[index] || [];
}

// walk a token stream the way the renderer will: evaluate ifs, pick alts,
// hand every marker to onToken (design 2.3 step 4 uses this for pov colours)
function walkTokens(tokens, state, nodeId, visitNumber, lineIndex, onToken) {
    for (const token of tokens) {
        switch (token.t) {
            case "mk":
                onToken(token);
                break;
            case "fx":
                // entry-time line effect: applied in source order, never drawn
                // (design 2.3 step 4; render uses renderLineList, not this walk)
                applyEffect(token, state);
                break;
            case "if": {
                const branch = evalCond(token.cond, state) ? token.then : token.else;
                for (const entry of branch) {
                    walkTokens(entry, state, nodeId, visitNumber, lineIndex, onToken);
                }
                break;
            }
            case "alt": {
                const branch = pickAltBranch(token, state, nodeId, visitNumber, lineIndex);
                for (const entry of branch) {
                    walkTokens(entry, state, nodeId, visitNumber, lineIndex, onToken);
                }
                break;
            }
            default:
                break; // lit and var carry no markers
        }
    }
}

function walkLineList(lines, state, nodeId, visitNumber, onToken) {
    for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
        const entry = lines[lineIndex];
        if (entry.length === 1 && entry[0].t === "if") {
            // block form: only the taken branch is ever visible
            const branch = evalCond(entry[0].cond, state) ? entry[0].then : entry[0].else;
            walkLineList(branch, state, nodeId, visitNumber, onToken);
        } else {
            walkTokens(entry, state, nodeId, visitNumber, lineIndex, onToken);
        }
    }
}

// every pov a visible line will name gets its colour assigned once, from the
// seeded rng, while the node is entered (design 2.3 step 4)
function assignVisiblePovs(state, node, variant, nodeId) {
    const seen = new Set();
    const consider = pov => {
        if (!pov || seen.has(pov)) return;
        seen.add(pov);
        assignPovColour(state, pov, variant.pov);
    };
    consider(variant.pov);
    consider(variant.messagepov);
    const visitNumber = state.visits[nodeId] || 0; // pre-increment: this visit
    walkLineList(variant.lines, state, nodeId, visitNumber, token => {
        if (token.k === "pov" || token.k === "message" || token.k === "messageUnsent") {
            consider(token.v);
        }
    });
}

// ---- flow (design 2.3) -----------------------------------------------------

// the choices on screen right now: gated by conditions, revisit, and by a
// live `next` (an auto-continuing node never surfaces its choices)
// the stored variant index a state resolved to, mirroring nodeVariant
function variantIndexFor(state, node, index) {
    const stored = state.variants[index];
    return Number.isInteger(stored) && stored >= 0 && stored < node.variants.length ? stored : 0;
}

// once: consumed choices live here as node:variant:index (design 1.3)
function usedKey(nodeId, variantIndex, choiceIndex) {
    return `${nodeId}:${variantIndex}:${choiceIndex}`;
}

// inline picks add the block position to the key: b is stable per variant
// and c is the raw index inside the block (design 1.3/2.2)
function inlineUsedKey(nodeId, variantIndex, b, c) {
    return `${nodeId}:${variantIndex}:${b}:${c}`;
}

// a pushed choice consumes its global push key instead of the per-node
// triple, so one pick hides every copy on every node (design 1.12)
function choiceUsedKey(nodeId, variantIndex, choiceIndex, choice) {
    return choice && choice.push
        ? `push:${choice.push}`
        : usedKey(nodeId, variantIndex, choiceIndex);
}

// find the /choices token with this block position anywhere in the variant
function findInlineBlock(lines, b) {
    for (const entry of lines || []) {
        for (const token of entry) {
            if (token.t === "choices") {
                if (token.b === b) return token;
                // a `then` thread may hold a nested block (design 1.3)
                for (const choice of token.choices) {
                    if (choice.then) {
                        const found = findInlineBlock(choice.then, b);
                        if (found) return found;
                    }
                }
            } else if (token.t === "if") {
                const found = findInlineBlock(token.then, b) || findInlineBlock(token.else, b);
                if (found) return found;
            } else if (token.t === "alt") {
                for (const branch of token.branches) {
                    const found = findInlineBlock(branch, b);
                    if (found) return found;
                }
            }
        }
    }
    return null;
}

// the gates for one inline choice: mirror visibleChoices, minus liveNext
// (a mid-node block fires regardless) and with the block in the keys
function inlineChoiceVisible(state, nodeId, variantIndex, step, b, c, choice) {
    if (choice.once && state.used.includes(inlineUsedKey(nodeId, variantIndex, b, c))) return false;
    if (choice.if && !evalCond(choice.if, state)) return false;
    if (!chanceOffered(state, nodeId, `${b}:${c}`, choice.chance)) return false;
    if (!choice.to) return true; // continue flavor: no target to revisit
    const target = storyData.nodes[choice.to];
    if (!target) return true;
    const alreadyVisited = state.path.slice(0, step + 1).includes(choice.to);
    if (choice.menu) return !alreadyVisited; // the index hides what's read
    return !alreadyVisited || target.revisit;
}

// the lock reason when `if` is the gate that failed and nothing else hides
// this block's choice; null = not locked-visible (design 4.4), the inline
// twin of lockedChoices
function inlineLockReason(state, nodeId, variantIndex, step, b, c, choice) {
    if (!choice.lock || !choice.if) return null;
    if (choice.once && state.used.includes(inlineUsedKey(nodeId, variantIndex, b, c))) return null;
    if (evalCond(choice.if, state)) return null;
    if (!chanceOffered(state, nodeId, `${b}:${c}`, choice.chance)) return null;
    if (choice.to) {
        const target = storyData.nodes[choice.to];
        const read = target && state.path.slice(0, step + 1).includes(choice.to);
        if (read && (choice.menu || !target.revisit)) {
            return null;
        }
    }
    return choice.lock;
}

// chance is a pure offer predicate over the state blob: same seed, node,
// choice index and visit number = same roll, with no write to state (1.3)
function chanceOffered(state, nodeId, choiceIndex, chance) {
    if (chance === undefined || chance >= 100) return true;
    if (chance <= 0) return false;
    const visit = state.visits[nodeId] || 0;
    return hash32(state.rng.seed, nodeId, choiceIndex, visit) % 100 < chance;
}

function visibleChoices(state, node, variant, path, index) {
    if (liveNext(state, node)) return [];
    const nodeId = path[index];
    const variantIndex = variantIndexFor(state, node, index);
    return (variant.choices || []).filter((choice, choiceIndex) => {
        if (choice.heading) return false; // section header, not a choice (4.19)
        if (state.popped && state.popped.includes(choice.label)) return false;
        if (state.pushed && state.pushed.includes(choice.label)) return true;
        if (choice.once && state.used.includes(choiceUsedKey(nodeId, variantIndex, choiceIndex, choice))) return false;
        if (choice.if && !evalCond(choice.if, state)) return false;
        if (!chanceOffered(state, nodeId, choiceIndex, choice.chance)) return false;
        const target = storyData.nodes[choice.to];
        if (!target) return true; // unimplemented, sure, let it show
        const alreadyVisited = path.slice(0, index + 1).includes(choice.to);
        if (choice.menu) return !alreadyVisited; // the index hides what's read
        return !alreadyVisited || target.revisit;
    });
}

// choices whose `if` fails but that carry a `lock` reason: visible but
// disabled, reason under the label (design 4.4). Every other gate still
// hides them - only the if gate is rescued, and only when it is the gate
// that fails - so the filter mirrors visibleChoices exactly
function lockedChoices(state, node, variant, path, index) {
    if (liveNext(state, node)) return [];
    const nodeId = path[index];
    const variantIndex = variantIndexFor(state, node, index);
    return (variant.choices || []).filter((choice, choiceIndex) => {
        if (!choice.lock || !choice.if) return false;
        if (choice.once && state.used.includes(choiceUsedKey(nodeId, variantIndex, choiceIndex, choice))) return false;
        if (evalCond(choice.if, state)) return false; // open: it is clickable, not locked
        if (!chanceOffered(state, nodeId, choiceIndex, choice.chance)) return false;
        const target = storyData.nodes[choice.to];
        if (!target) return true;
        const alreadyVisited = path.slice(0, index + 1).includes(choice.to);
        if (choice.menu) return !alreadyVisited; // the index hides what's read
        return !alreadyVisited || target.revisit;
    });
}

function liveNext(state, node) {
    return Boolean(node.next && !node.end && (!node.nextIf || evalCond(node.nextIf, state)));
}

// a stored variant index wins; anything stale falls back to the first variant
function nodeVariant(node, index) {
    if (Number.isInteger(index) && index >= 0 && index < node.variants.length) {
        return node.variants[index];
    }
    return node.variants[0] || { lines: [], choices: [] };
}

// one turn: every queued entry counts down and anything due applies now, in
// the order it was queued (design 4.15); runs when a step lands, before the
// fresh entry's own effects, so a node overrides what the world did on the
// way in
function tickLater(state) {
    if (!state.later.length) return;
    const due = [];
    const rest = [];
    for (const entry of state.later) {
        if (entry.n <= 1) due.push(entry.fx);
        else rest.push({ n: entry.n - 1, fx: entry.fx });
    }
    state.later = rest;
    for (const fx of due) applyEffect(fx, state);
}

// append a node to the path and run its fresh-entry work (design 2.3 step 4);
// `at` is the choice's anchor, the one thing that seeds this step's display start;
// `entryPick` is the picking choice's index in the leaving node's variant
// (null = no pick; the echo reads it, design 4.4)
function decayRate(decay, char, axis, i) {
    if (Array.isArray(decay)) return Number(decay[i]) || 0;
    if (decay && typeof decay === "object") {
        const per = decay[char] && typeof decay[char] === "object" ? decay[char] : null;
        return Number(per ? per[axis] : decay[axis]) || 0;
    }
    return Number(decay) || 0;
}
function bandFor(bandCfg, axis) {
    if (bandCfg && typeof bandCfg === "object" && !Array.isArray(bandCfg)) return Number(bandCfg[axis]) || 0;
    return Number(bandCfg) || 0;
}
function resolveBaseline(kind, key, state) {
    const rules = storyData.baselines?.[kind]?.[key];
    if (!rules) return null;
    for (const rule of rules) {
        if (rule.if && !evalCond(rule.if, state)) continue;
        return rule.centroid || null;
    }
    return null;
}
function decayAxes(bucket, axes, target, rateFor, bandCfg) {
    axes.forEach((axis, i) => {
        if (typeof bucket?.[axis] !== "number") return;
        const rate = rateFor(axis, i);
        if (!rate) return;
        const goal = Number(target?.[i]) || 0;
        const delta = bucket[axis] - goal;
        const excess = Math.abs(delta) - bandFor(bandCfg, axis);
        if (excess <= 0) return;
        bucket[axis] -= Math.sign(delta) * excess * rate;
    });
}
function decayOn(decay) {
    const anyNum = (o) => typeof o === "object" && o !== null
        ? Object.values(o).some(v => (v && typeof v === "object") ? anyNum(v) : Number(v) > 0)
        : Number(decay) > 0;
    return anyNum(decay);
}
function applyDecay(state) {
    // per-day settling: axes return toward their derived baselines,
    // overshoot beyond the dead-zone band only (symmetric: lows
    // recover to baseline too; to keep a low, shift the baseline)
    const moodDecay = config.mood?.decay;
    if (state.mood && decayOn(moodDecay)) {
        for (const [char, axesOf] of Object.entries(state.mood)) {
            decayAxes(axesOf, config.mood?.axes || [], resolveBaseline("mood", char, state),
                (axis, i) => decayRate(moodDecay, char, axis, i) * (state.decayMods?.[char + "." + axis]?.mult ?? 1), (axis) => bandFor(config.mood?.deadzone, axis));
        }
    }
    const relDecay = config.relationship?.decay;
    if (state.relationship && decayOn(relDecay)) {
        for (const [pair, axesOf] of Object.entries(state.relationship)) {
            decayAxes(axesOf, config.relationship?.axes || [], resolveBaseline("relationship", pair, state),
                (axis, i) => decayRate(relDecay, pair, axis, i) * (state.decayMods?.[pair + "." + axis]?.mult ?? 1), (axis) => bandFor(config.relationship?.deadzone, axis));
        }
    }
    // thread decay: beats fade after a grace of day-ticks since the
    // last beat (done threads are terminal and never decay)
    const threadCfg = config.threads || {};
    for (const [name, tc] of Object.entries(threadCfg)) {
        const thread = state.threads?.[name];
        if (!thread || thread.done) continue;
        const per = Number(tc?.decay) || 0;
        if (!per) continue;
        if ((state.threadDays?.[name] || 0) > (Number(tc?.grace) || 0)) {
            thread.n = Math.max(0, thread.n - per);
        }
    }
    for (const name of Object.keys(state.threadDays || {})) {
        state.threadDays[name] += 1;
    }
    // var decay toward configured baselines (overshoot beyond band only)
    const varDecay = config.vars?.decay || {};
    for (const [vname, vc] of Object.entries(varDecay)) {
        const val = state.vars?.[vname];
        if (typeof val !== "number") continue;
        const goal = Number(vc?.baseline) || 0;
        const band = Number(vc?.deadzone) || 0;
        const rate = decayRate(vc?.rate, vname, vname, 0) * (state.decayMods?.["var:" + vname]?.mult ?? 1);
        if (!rate) continue;
        const delta = val - goal;
        const excess = Math.abs(delta) - band;
        if (excess <= 0) continue;
        state.vars[vname] = val - Math.sign(delta) * excess * rate;
    }
    // temporary flags: countdown after decay applies, expiry clears
    for (const [fname, left] of Object.entries(state.flagTimers || {})) {
        const nextLeft = left - 1;
        if (nextLeft <= 0) {
            delete state.vars[fname];
            delete state.flagTimers[fname];
        } else {
            state.flagTimers[fname] = nextLeft;
        }
    }
    for (const [key, mod] of Object.entries(state.decayMods || {})) {
        if (mod.days === null || mod.days === undefined) continue;
        mod.days -= 1;
        if (mod.days <= 0) delete state.decayMods[key];
    }
}
function variantHasDay(lines) {
    for (const line of lines || []) {
        for (const tok of line) {
            if (!tok || typeof tok !== "object") continue;
            if (tok.t === "mk" && tok.k === "day") return true;
            if (variantHasDay(tok.then) || variantHasDay(tok.else)) return true;
            if ((tok.branches || []).some(br => variantHasDay(br))) return true;
        }
    }
    return false;
}

function enterNode(state, nodeId, at, entryPick) {
    state.path.push(nodeId);
    state.resume.push(false); // fresh entries are never resume steps
    state.inline.push(null);
    state.anchors.push(at || null);
    state.picks.push(Number.isInteger(entryPick) && entryPick >= 0 ? entryPick : null);
    tickLater(state); // the step landed (2.3 step 3); the queue ticks before entry
    const node = storyData.nodes[nodeId];
    if (!node) {
        state.variants.push(null); // the validator warns; render shows a placeholder
        return;
    }

    let pick = 0;
    if (node.variants.length > 1) {
        // origin-keyed variants (`from:`): variants declaring the node
        // we just came from win; otherwise the default pool (no `from`)
        const prev =
            state.path.length > 1 ? state.path[state.path.length - 2] : null;
        const matches = node.variants.flatMap((v, i) =>
            v.from?.includes(prev) ? [i] : [],
        );
        const defaults = node.variants.flatMap((v, i) =>
            v.from?.length ? [] : [i],
        );
        const pool = matches.length
            ? matches
            : defaults.length
              ? defaults
              : node.variants.map((_, i) => i);
        pick = pool[Math.floor(rngValue(state) * pool.length)];
    }
    state.variants.push(pick);

    const variant = node.variants[pick];
    if (variantHasDay(variant.lines)) {
        if (state.lastDayNode !== nodeId) {
            if (state.lastDayNode !== null && state.lastDayNode !== undefined) applyDecay(state);
            state.lastDayNode = nodeId;
        }
    }
    if (variant.effects) {
        for (const effect of variant.effects) applyEffect(effect, state);
    }

    assignVisiblePovs(state, node, variant, nodeId);

    state.visits[nodeId] = (state.visits[nodeId] || 0) + 1;
}

// the one place state changes: pure with respect to the caller's blob
function applyTransition(state, action) {
    const next = structuredClone(state);
    // a snapshot per entered node so the renderer can draw each step from the
    // state exactly as it was right after that step's entry
    const steps = [];
    const enter = (nodeId, at, entryPick) => {
        enterNode(next, nodeId, at, entryPick);
        steps.push({ index: next.path.length - 1, nodeId, state: structuredClone(next) });
    };
    // a resume step: the caller reappears with its choices only (design 1.9);
    // the pop itself is no pick, so its response inherits (design 4.4)
    const resumeCaller = record => {
        next.path.push(record.id);
        next.variants.push(record.variant);
        next.resume.push(true);
        next.inline.push(null);
        next.picks.push(null);
        next.anchors.push(null);
        tickLater(next); // a pop is still a node entered (4.15)
        steps.push({
            index: next.path.length - 1,
            nodeId: record.id,
            state: structuredClone(next),
        });
    };

    if (action.type === "start") {
        next.path = [];
        next.variants = [];
        next.vars = {};
        next.visits = {};
        next.used = [];
        next.call = [];
        next.resume = [];
        next.inline = [];
        next.picks = [];
        next.anchors = [];
        next.threads = {};
        next.povColours = { ...(config.povColours || {}) };
        next.later = []; // a fresh run starts with nothing pending (4.15)
        next.rng = { seed: action.seed ?? newSeed(), n: 0 };
        next.mood = {}; // mood/relationship reset on fresh run
        next.relationship = {};
        next.lastDayNode = null;
        next.decayMods = {};
        next.threadDays = {};
        next.flagTimers = {};
        const starts = Object.keys(storyData.nodes).filter(id => storyData.nodes[id].start);
        if (!starts.length) error("No starting story nodes defined");
        // a replay can name the start node; a fresh run picks at random
        const nodeId = action.node || starts[Math.floor(Math.random() * starts.length)];
        enter(nodeId);
        return { state: next, steps };
    }

    if (action.type === "restart") {
        return applyTransition(emptyState(), { type: "start" });
    }

    if (action.type === "choice" || action.type === "advance") {
        const nodeId = next.path[next.path.length - 1];
        const node = storyData.nodes[nodeId];
        if (!node) return { state: next, steps: [] };
        const variant = nodeVariant(node, next.variants[next.variants.length - 1]);

        // a terminator inside a tunnel pops back to the caller instead of
        // offering restart (design 1.9)
        if (action.type === "advance" && node.end && next.call.length) {
            resumeCaller(next.call.pop());
            return { state: next, steps };
        }

        // next is unconditional: it wins over any choices on the node
        if (action.type === "advance" && liveNext(state, node)) {
            enter(node.next);
            return { state: next, steps };
        }

        const visible = visibleChoices(next, node, variant, next.path, next.path.length - 1);
        let choice = null;
        if (action.type === "advance") {
            // a lone visible choice follows itself; when only fallbacks are
            // visible the first one is taken (design 1.3)
            const real = visible.filter(candidate => !candidate.fallback);
            if (!real.length && visible.length) choice = visible[0];
            else if (visible.length === 1) choice = visible[0];
        } else {
            choice = visible[action.index];
        }
        if (!choice) return { state: next, steps: [] };

        // the picking choice's index in this node's variant: what the echo
        // resolves the entered step's response from (design 4.4)
        const choiceIndex = variant.choices.indexOf(choice);

        // consume before effects, per the transition order (design 2.3)
        if (choice.once) {
            const key = choiceUsedKey(nodeId, variantIndexFor(next, node, next.path.length - 1), choiceIndex, choice);
            if (!next.used.includes(key)) next.used.push(key);
        }
        if (choice.effects) {
            for (const effect of choice.effects) applyEffect(effect, next);
        }
        if (choice.then) {
            const visitNumber = Math.max(0, (next.visits[nodeId] || 1) - 1);
            walkLineList(choice.then, next, nodeId, visitNumber, token => {
                if (token.k === "pov" || token.k === "message" || token.k === "messageUnsent") {
                    assignPovColour(next, token.v, variant.pov);
                }
            });
        }
        if (choice.return) {
            // effects ran first; an empty stack goes nowhere (design 1.9)
            if (!next.call.length) return { state: next, steps: [] };
            const record = next.call.pop();
            if (choice.to) enter(choice.to, choice.at, choiceIndex);
            else resumeCaller(record);
            return { state: next, steps };
        }
        if (choice.call) {
            // the record keeps the caller's id and picked variant (design 1.9)
            next.call.push({
                id: nodeId,
                variant: next.variants[next.variants.length - 1],
            });
        }
        // a clock's expiry (action.timeout) enters timeoutTo with the same
        // effects and bookkeeping; no at lands there (design 4.5)
        if (action.timeout && choice.timeoutTo) enter(choice.timeoutTo, null, choiceIndex);
        else enter(choice.to, choice.at, choiceIndex);
        return { state: next, steps };
    }

    if (action.type === "inline") {
        // a mid-node pick (design 1.3/2.3): continue flavors only deepen the
        // current step, exit flavors also enter their target; steps[0] is
        // always the current step's post-pick snapshot (the record itself)
        const step = next.path.length - 1;
        const nodeId = next.path[step];
        const node = storyData.nodes[nodeId];
        if (!node) return { state: next, steps: [] };
        const variantIndex = variantIndexFor(next, node, step);
        const variant = nodeVariant(node, next.variants[step]);
        const block = findInlineBlock(variant.lines, action.b);
        const choice = block ? block.choices[action.c] : null;
        if (!choice) return { state: next, steps: [] };
        if (!inlineChoiceVisible(next, nodeId, variantIndex, step, action.b, action.c, choice)) {
            return { state: next, steps: [] };
        }

        // consume before effects, per the transition order (design 2.3)
        if (choice.once) {
            const key = inlineUsedKey(nodeId, variantIndex, action.b, action.c);
            if (!next.used.includes(key)) next.used.push(key);
        }
        if (choice.effects) {
            for (const effect of choice.effects) applyEffect(effect, next);
        }
        if (choice.then) {
            // a thread's fx and pov colours run at pick time, after the
            // choice's effects and before the record (design 2.3); the entry
            // walk never descended into the block's lines
            const visitNumber = Math.max(0, (next.visits[nodeId] || 1) - 1);
            walkLineList(choice.then, next, nodeId, visitNumber, token => {
                if (token.k === "pov" || token.k === "message" || token.k === "messageUnsent") {
                    assignPovColour(next, token.v, variant.pov);
                }
            });
        }
        if (choice.return && !next.call.length) {
            // effects ran first; an empty stack discards the pick (1.9)
            return { state: next, steps: [] };
        }

        // the record sits on the step it fired in (design 2.2); the snapshot
        // is taken here so replay can tell a record step from an entry step
        if (!Array.isArray(next.inline[step])) next.inline[step] = [];
        next.inline[step].push({ b: action.b, c: action.c });
        steps.push({ index: step, nodeId, state: structuredClone(next) });

        if (choice.return) {
            const record = next.call.pop();
            if (choice.to) enter(choice.to, choice.at);
            else resumeCaller(record);
            return { state: next, steps };
        }
        if (!choice.to) return { state: next, steps }; // continue flavor
        if (choice.call) {
            next.call.push({ id: nodeId, variant: next.variants[step] });
        }
        enter(choice.to, choice.at);
        return { state: next, steps };
    }

    return { state: next, steps: [] };
}

// rebuild the state after every step of a shared link or a save: same seed,
// same choices, so variant picks and pov colours re-derive exactly; inline
// records replay before the path transition that left their step (design 2.2)
function computeStepStates(target) {
    if (!target.path.length) return [];
    replayingMeta = true; // replay recomputes effects but grants no meta (4.3)
    try {
        const states = [];
        let current = applyTransition(emptyState(), {
            type: "start",
            node: target.path[0],
            seed: target.rng.seed,
        }).state;
        states.push(current);

        const recordsOf = index =>
            target.inline && Array.isArray(target.inline[index]) ? target.inline[index] : [];

        for (let i = 1; i < target.path.length; i++) {
            const step = i - 1;
            let produced = false;
            for (const record of recordsOf(step)) {
                const result = applyTransition(current, { type: "inline", b: record.b, c: record.c });
                if (!result.steps.length) break; // stale or gated record
                if (result.steps.length === 2) {
                    // an exit (or early return) record: it is the transition
                    // that produced path[i] itself
                    if (result.state.path[i] !== target.path[i]) break;
                    states[step] = result.steps[0].state;
                    current = result.state;
                    states.push(result.steps[1].state);
                    produced = true;
                    break;
                }
                // a continue only deepens its own step (steps.length === 1)
                current = result.state;
                states[step] = current;
            }
            if (produced) continue;

            const prevId = current.path[current.path.length - 1];
            const node = storyData.nodes[prevId];
            const stack = current.call.length ? current.call[current.call.length - 1] : null;
            let result = null;
            if (node && node.end && stack && stack.id === target.path[i]) {
                // a pop: advancing the terminator resumes the caller (design 1.9)
                result = applyTransition(current, { type: "advance" });
            } else if (node && liveNext(current, node) && node.next === target.path[i]) {
                result = applyTransition(current, { type: "advance" });
            } else if (node) {
                const variant = nodeVariant(node, current.variants[current.variants.length - 1]);
                const visible = visibleChoices(current, node, variant, current.path, current.path.length - 1);
                // the blob's recorded pick wins when it still maps into the
                // visible list and really led here, so a same-target choice
                // echoes its real label on a shared link (design 4.4)
                const recorded = Array.isArray(target.picks) ? target.picks[i] : null;
                let index = -1;
                let timed = false;
                if (Number.isInteger(recorded) && recorded >= 0) {
                    const chosen = (variant.choices || [])[recorded];
                    const mapped = chosen ? visible.indexOf(chosen) : -1;
                    if (mapped >= 0) {
                        if (chosen.to === target.path[i]) index = mapped;
                        else if (chosen.timeoutTo === target.path[i]) {
                            index = mapped;
                            timed = true;
                        } else if (chosen.return && !chosen.to && stack && stack.id === target.path[i]) {
                            index = mapped;
                        }
                    }
                }
                if (index < 0) {
                    // first visible choice leading to the recorded target; choice
                    // effects are identical across same-target choices (design 1.3)
                    index = visible.findIndex(choice => choice.to === target.path[i]);
                    timed = false;
                    if (index < 0) {
                        // a clock's expiry recorded timeoutTo as the next step (4.5)
                        index = visible.findIndex(choice => choice.timeoutTo === target.path[i]);
                        timed = index >= 0;
                    }
                }
                if (index >= 0) {
                    const action = { type: "choice", index };
                    if (timed) action.timeout = true;
                    result = applyTransition(current, action);
                } else {
                    // a return choice pops to the caller without naming a target
                    const ret = visible.findIndex(choice => choice.return && !choice.to);
                    if (ret >= 0 && stack && stack.id === target.path[i]) {
                        result = applyTransition(current, { type: "choice", index: ret });
                    }
                }
            }
            if (!result || !result.steps.length) break; // stale link: render as far as it still makes sense
            current = result.state;
            states.push(current);
        }

        // the last step's continues replay after the loop: they never grow
        // the path, so no path[i] guards them (accept only steps.length 1);
        // a link that already went stale mid-replay gets no trailing pass
        if (states.length === target.path.length) {
            const last = states.length - 1;
            for (const record of recordsOf(last)) {
                const result = applyTransition(current, { type: "inline", b: record.b, c: record.c });
                if (result.steps.length !== 1) break;
                current = result.state;
                states[last] = current;
            }
        }
        graftInputVars(states, target);
        return states;
    } finally {
        replayingMeta = false;
    }
}

// ---- text input state (design 4.6) ----------------------------------------
// only a reader ever sets an input var, so a replay cannot recompute it: it
// is carried across a rebuild, from the first node in the route that asks
function linesAskInput(entries, name) {
    for (const entry of entries || []) {
        if (!Array.isArray(entry)) continue;
        for (const token of entry) {
            if (token.t === "input" && token.var === name) return true;
            if (token.t === "if" && (linesAskInput(token.then, name) || linesAskInput(token.else, name))) return true;
            if (token.t === "alt" && (token.branches || []).some(branch => linesAskInput(branch, name))) return true;
        }
    }
    return false;
}

function inputVarNames() {
    if (inputVarCache) return inputVarCache;
    const names = new Set();
    const nodes = storyData ? Object.values(storyData.nodes) : [];
    for (const node of nodes) {
        for (const variant of node.variants || []) {
            for (const entry of variant.lines || []) {
                if (!Array.isArray(entry)) continue;
                for (const token of entry) if (token.t === "input") names.add(token.var);
            }
        }
    }
    inputVarCache = names;
    return names;
}
let inputVarCache = null;

// the first step whose node can ask for `name`; everything before it replays
// exactly as the original run did, with the var still unset
function inputFloor(path, name) {
    for (let i = 0; i < path.length; i++) {
        const node = storyData && storyData.nodes[path[i]];
        if (node && (node.variants || []).some(variant => linesAskInput(variant.lines, name))) return i;
    }
    return -1;
}

function graftInputVars(states, target) {
    for (const name of inputVarNames()) {
        if (!(name in target.vars)) continue;
        const floor = inputFloor(target.path, name);
        if (floor < 0) continue;
        for (let i = floor; i < states.length; i++) {
            if (states[i] && !(name in states[i].vars)) states[i].vars[name] = target.vars[name];
        }
    }
}

// launch links (4.40) plant an example state rather than replaying a run;
// only autostart links adopt its vars/visits/threads on top of the replay
function applyLaunchOverrides(state, target) {
    if (!state || !target) return;
    if (target.vars) Object.assign(state.vars, target.vars);
    if (target.visits) Object.assign(state.visits, target.visits);
    if (target.threads) Object.assign(state.threads, target.threads);
}

// ---- visual machinery (design 2.4: the unchanged surface) ------------------

// follow the bottom only while the reader is at the bottom (design 4.8): a
// reader who scrolled up to re-read keeps their place, while a follow in
// flight keeps scrolling so content appended mid-animation isn't stranded
let followActive = false;
let followTimer = 0;
function endFollow() {
    followActive = false;
}
// design 4.8: the flag answers "where was the reader before this content
// existed" - tracked from the scroll events themselves, so an append taller
// than the 120px window still follows, while a reader who scrolled up keeps
// their place; scrolling back down re-arms the follow by distance alone
let atBottom = true;
function noteAtBottom() {
    const box = document.body.classList.contains("presentation-textbox");
    atBottom = box
        ? storyContainer.scrollHeight - (storyContainer.scrollTop + storyContainer.clientHeight) <= 120
        : document.body.scrollHeight - (window.scrollY + window.innerHeight) <= 120;
    // back at the bottom the reader already found the pill's target (4.39)
    if (atBottom) {
        const pill = document.getElementById("new-messages");
        if (pill && !pill.hidden) pill.hidden = true;
    }
}
window.addEventListener("scroll", noteAtBottom, { passive: true });
storyContainer.addEventListener("scroll", noteAtBottom, { passive: true });
window.addEventListener("resize", noteAtBottom, { passive: true });

function keepView() {
    refreshJumpLive(); // the button tracks every draw and scroll (4.22)
    // a keep fires while the reader never left the bottom, whatever pause
    // came before the append; followActive stays the in-flight guard so a
    // follow mid-glide absorbs content appended mid-animation (4.8)
    if (!atBottom && !followActive) return;
    followActive = true;
    clearTimeout(followTimer);
    followTimer = setTimeout(endFollow, 1200);
    const box = document.body.classList.contains("presentation-textbox");
    if (box) {
        storyContainer.scrollTo({
            top: storyContainer.scrollHeight,
            behavior: motionReduced() ? "auto" : "smooth"
        });
    } else {
        window.scrollTo({
            top: document.body.scrollHeight,
            behavior: motionReduced() ? "auto" : "smooth"
        });
    }
}
// a wheel/touch away from the bottom ends the flight immediately, so the
// next reveal checks distance alone and stays put
window.addEventListener("scrollend", () => {
    endFollow();
    refreshJumpLive(); // the button rechecks when a scroll settles (4.25)
});
storyContainer.addEventListener("scrollend", endFollow);

// jump to the live line (4.22): book mode only, and only while the window
// is away from the bottom - the follow's own 120px rule
function refreshJumpLive() {
    const btn = document.getElementById("jump-live");
    if (!btn) return;
    const onTitle = document.body.classList.contains("on-title");
    const box = document.body.classList.contains("presentation-textbox");
    const near = document.body.scrollHeight - (window.scrollY + window.innerHeight) <= 120;
    btn.hidden = onTitle || box || near;
}
window.addEventListener("scroll", refreshJumpLive, { passive: true });
document.getElementById("jump-live").addEventListener("click", () => {
    // glide down and hold the follow while it runs, so a draw landing
    // mid-glide keeps the view (same shape as keepView)
    window.scrollTo({
        top: document.body.scrollHeight,
        behavior: motionReduced() ? "auto" : "smooth"
    });
    followActive = true;
    clearTimeout(followTimer);
    followTimer = setTimeout(endFollow, 1200);
});

// the new-messages pill (4.39): a message landing while the reader is
// scrolled up floats this over the thread instead of yanking the view
function showNewMessages() {
    const pill = document.getElementById("new-messages");
    if (pill) pill.hidden = false;
}
document.getElementById("new-messages").addEventListener("click", event => {
    event.currentTarget.hidden = true;
    const box = document.body.classList.contains("presentation-textbox");
    if (box) {
        storyContainer.scrollTo({
            top: storyContainer.scrollHeight,
            behavior: motionReduced() ? "auto" : "smooth"
        });
    } else {
        window.scrollTo({
            top: document.body.scrollHeight,
            behavior: motionReduced() ? "auto" : "smooth"
        });
    }
    followActive = true;
    clearTimeout(followTimer);
    followTimer = setTimeout(endFollow, 1200);
});

async function loadConfig() {
    let configText;
    try {
        let res = await fetch("config.yaml");
        if (!res.ok) throw new Error("config.yaml not found");
        configText = await res.text();
    } catch {
        let res = await fetch("../config.yaml");
        if (!res.ok) throw new Error("No config.yaml found");
        configText = await res.text();
    }

    if (!configText.trim()) {
        throw new Error("Config file is empty");
    }

    config = jsyaml.load(configText);
}

// theme.* in config.yaml is the author's styling block; fold it into the
// legacy top-level keys so the rest of the engine keeps one source of truth
// design 4.33: text on a full-accent surface picks by the accent's
// luminance - whichever of the story's two text colours contrasts best -
// so the story's accent and a reader's override (4.32) both stay readable
function syncAccentText(accent) {
    const lumOf = value => {
        const hit = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(value || "").trim());
        if (!hit) return null;
        let h = hit[1];
        if (h.length === 3) h = h.split("").map(c => c + c).join("");
        const channel = i => parseInt(h.slice(i, i + 2), 16) / 255;
        const lin = c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
        return 0.2126 * lin(channel(0)) + 0.7152 * lin(channel(1)) + 0.0722 * lin(channel(2));
    };
    const lum = lumOf(accent);
    if (lum === null) return;
    const contrast = candidate => {
        const other = lumOf(candidate);
        if (other === null) return 0;
        const hi = Math.max(lum, other);
        const lo = Math.min(lum, other);
        return (hi + 0.05) / (lo + 0.05);
    };
    const light = config.textColour || "#e8e6e3";
    const dark = config.darkTextColour || "#1b1b1f";
    document.documentElement.style.setProperty(
        "--accent-text",
        contrast(light) >= contrast(dark) ? light : dark
    );
}

// transition speed (4.32): 100 keeps the story's configured timings, 0
// swaps instantly; reduced motion outranks the slider at every site that
// already checks it, and null in settings means the story's own value
function transitionScale() {
    return (settings.transitionSpeed ?? 100) / 100;
}

function scaledMs(ms) {
    return Math.round(ms * transitionScale());
}

function applyTheme() {
    const theme = config.theme || {};
    config.textColour = theme.textColour ?? config.textColour ?? "#e8e6e3";
    config.darkTextColour = theme.darkTextColour ?? config.darkTextColour ?? "#1b1b1f";
    config.backgroundColour = theme.backgroundColour ?? config.backgroundColour ?? "#0e0e12";
    // the reader's accent override wins over the story's (4.32); the
    // luminance rule below keeps text on any picked colour readable (4.33)
    config.accentColour = settings.accentColour || (theme.accentColour ?? config.redoButtonColour ?? "#c4b5fd");
    config.povStyle = theme.povStyle === "box" ? "box" : "header";

    const root = document.documentElement.style;
    root.setProperty("--text", config.textColour);
    root.setProperty("--dark-text", config.darkTextColour);
    root.setProperty("--bg", config.backgroundColour);
    root.setProperty("--accent", config.accentColour);
    syncAccentText(config.accentColour);
    // the reader's font override wins too; removing the property hands the
    // stylesheet its default back (4.32), and the UI font never moves
    const font =
        settings.storyFont === "sans"
            ? 'system-ui, "Segoe UI", sans-serif'
            : settings.storyFont === "mono"
                ? 'ui-monospace, "SF Mono", Menlo, Consolas, monospace'
                : theme.font;
    if (font) root.setProperty("--font", font);
    else root.removeProperty("--font");
    if (theme.uiFont) root.setProperty("--ui-font", theme.uiFont);
    if (theme.cornerRadius) root.setProperty("--radius", theme.cornerRadius);

    // chrome bases (design 4.18): each surface keeps its mix recipe and
    // only takes a new base colour; absent keys leave the var following
    // --bg / --accent as the stylesheet declares
    if (theme.panelColour) root.setProperty("--panel", theme.panelColour);
    if (theme.toolbarColour) root.setProperty("--bar", theme.toolbarColour);
    if (theme.choiceColour) root.setProperty("--choice", theme.choiceColour);
    if (theme.toastColour) root.setProperty("--toast", theme.toastColour);

    // the escape hatch: any CSS variable the engine does not name, applied
    // last so it can override a named key above
    if (theme.custom && typeof theme.custom === "object") {
        for (const [name, value] of Object.entries(theme.custom)) {
            root.setProperty(name.startsWith("--") ? name : `--${name}`, String(value));
        }
    }

    // design 4.8: the node entrance reads its duration from the config,
    // scaled by the reader's transition speed (4.32)
    const nodeEnter = Number(config.nodeTransitionTime);
    root.setProperty("--node-enter-dur", `${scaledMs(Number.isFinite(nodeEnter) ? nodeEnter : 400)}ms`);
}

// the named colour list feeds pov assignment; marker matching now happens at
// build time, so the runtime keeps no marker regexes (design 2.4)
async function loadColours() {
    const text = await fetch("named_colours").then(r => r.text());
    colours = text.toLowerCase().split(/\r?\n/).filter(Boolean);
}

// bumped whenever the view is cleared so an in-flight render can notice it
// has been superseded and stop rather than appending to a wiped container
let renderGeneration = 0;

// true only while the live path draws: replay (4.3) rebuilds states but never
// grants meta, so `read` is written from here and nowhere else
let liveRender = false;

// every timed wait funnels through here so Skip can cut them short
let skipMode = false;
const pendingWaits = new Set();

function wait(ms) {
    if (skipMode) return Promise.resolve();
    return new Promise(resolve => {
        const entry = {};
        entry.timer = setTimeout(finish, ms);
        function finish() {
            clearTimeout(entry.timer);
            pendingWaits.delete(entry);
            resolve();
        }
        entry.finish = finish;
        pendingWaits.add(entry);
    });
}

function triggerSkip() {
    if (pendingInput) return; // an unprompted input holds the story (4.6)
    if (rollbackGate) disarmRollbackGate(); // skip walks out of a rollback park
    wakeLineParks(); // and out of a parked textbox line (4.21)
    skipMode = true;
    // a running clock drains instantly: skipping never waits (4.5)
    if (countdown) {
        clearTimeout(countdown.timer);
        countdown.left = 0;
        if (!countdown.paused) scheduleCountdown(0);
    }
    for (const entry of [...pendingWaits]) entry.finish();
}

// skip-read (design 4.4): skipping survives a node boundary only into a node
// already read, and stops before the first new one draws
function stopSkipAtUnread(pathBefore, state) {
    if (!skipMode || state.path.length <= pathBefore) return;
    const entered = state.path[state.path.length - 1];
    if (!loadMeta().read.includes(entered)) skipMode = false;
}

// recorded as lines render, replayed when the history panel opens
let storyHistory = [];

// the journal (design 4.26): resolved /journal text in read order, never in
// the state blob - a replay re-derives it from the lines that wrote it
let journalEntries = [];

// rollback (design 4.4): the serialized blob at the last entry, so a push
// only clones state when something actually moved, and a park gate that
// holds the last node's walk until the reader steps it forward again.
// rollbackCarry reattaches the snapshots a rebuild would otherwise flatten:
// a replay draws each step with that step's final state, so a mid-step move
// (a pick) only survives if the old entries ride along (4.4 P12)
let lastHistorySer = null;
let rollbackGate = null; // {target} = park once storyHistory reaches it
let parkWaiters = [];
let rollbackCarry = null; // per-index entry.state from the history being rebuilt

function armRollbackGate(target) {
    rollbackGate = { target };
}

function wakeParks() {
    const waiters = parkWaiters;
    parkWaiters = [];
    for (const resolve of waiters) resolve();
}

function disarmRollbackGate() {
    rollbackGate = null;
    wakeParks();
}

// the walk parks exactly where it stood - nested branches included - and
// a generation bump from clearView aborts the stale park on wake
async function maybeParkRollback(ctx) {
    while (rollbackGate && storyHistory.length >= rollbackGate.target) {
        refreshHistoryList(); // the panel repaints at the park, not at release
        refreshThreadsList();
        refreshJournalList();
        await new Promise(resolve => parkWaiters.push(resolve));
        if (ctx.generation !== renderGeneration) return;
    }
}

// every rendered line records itself here: the entry names its step (4.4),
// carries the state it was drawn in when the blob moved (P12) and the
// sticky chapter it drew under, for the history grouping (4.22)
async function recordLine(html, pov, ctx, echo = false) {
    if (ctx.generation !== renderGeneration) return; // a wiped page never records
    const ser = JSON.stringify(ctx.state);
    const i = storyHistory.length;
    const entry = { html, pov, step: ctx.stepIndex, chapter: chapterForState(ctx.state) };
    if (echo) entry.echo = true; // the standing response row, chips in the panel (4.34)
    if (rollbackCarry && i < rollbackCarry.length) {
        // rebuilding a prefix: the history being rebuilt owns the snapshots,
        // so a shared entry stays shared and a mid-step move keeps its state
        if (rollbackCarry[i]) entry.state = rollbackCarry[i];
    } else if (ser !== lastHistorySer) {
        entry.state = structuredClone(ctx.state);
    }
    lastHistorySer = ser;
    storyHistory.push(entry);
    updateRollbackButton();
    await maybeParkRollback(ctx);
    return entry; // a message line stashes the row its events rewrite (4.39)
}

// advance a parked rollback by exactly one line: re-arm the target past
// the next entry and let the walk continue (design 4.4)
function stepForwardFromPark() {
    if (!rollbackGate) return;
    rollbackGate.target = storyHistory.length + 1;
    wakeParks();
}

// textbox pacing (design 4.21): a paced draw parks the line loop here
// between lines, and the advance releases it; same generation abort as
// the rollback park above
let lineParkWaiters = [];
let linePacing = false; // a paced textbox draw is in flight
let lineDone = false; // the current line was finished by a click

function wakeLineParks() {
    const waiters = lineParkWaiters;
    lineParkWaiters = [];
    for (const resolve of waiters) resolve();
}

async function parkForLine(ctx) {
    if (!linePacing || skipMode || ctx.generation !== renderGeneration) return;
    // auto reading releases the park on its own beat instead of a click,
    // and re-checks the setting when the beat lands (4.22)
    let beat = null;
    const parkDelay = autoDelay();
    if (settings.autoRead && parkDelay !== null) {
        beat = setTimeout(() => {
            if (settings.autoRead) wakeLineParks();
        }, parkDelay);
    }
    await new Promise(resolve => lineParkWaiters.push(resolve));
    if (beat) clearTimeout(beat);
    if (ctx.generation !== renderGeneration) return; // wiped while parked
}

// the live page's mode: the reader's override wins, else the node's own
// key, else the author's config (4.21, kill-switch at 4.32)
function nodePresentation(node) {
    if (settings.presentation) return settings.presentation;
    return (node && node.presentation) || config.presentation || "book";
}

function setPresentation(mode) {
    document.body.classList.toggle("presentation-textbox", mode === "textbox");
    refreshJumpLive(); // the box scrolls itself, so the button goes with the mode
}

// step one line back: the entry's snapshot (or the nearest earlier one)
// restored with a history target, exactly like a jump but line-granular;
// the prefix's snapshots ride along so the rebuild keeps mid-step moves
function rollbackTo(index) {
    if (index < 0 || index >= storyHistory.length) return;
    if (index === storyHistory.length - 1) return; // already showing it
    let snap = null;
    for (let i = index; i >= 0; i--) {
        if (storyHistory[i].state) {
            snap = storyHistory[i].state;
            break;
        }
    }
    if (!snap) return;
    const carry = storyHistory.slice(0, index + 1).map(e => e.state || null);
    restoreState(snap, index + 1, carry).then(refreshHistoryList).then(refreshThreadsList).then(refreshJournalList);
}

// the toolbar button and Ctrl+Z both step back one line; inert while a
// line is still typing (design 4.4)
function rollbackOne() {
    const parked = rollbackGate && parkWaiters.length > 0;
    if (textRevealing && !parked) return;
    if (storyHistory.length < 2) return;
    rollbackTo(storyHistory.length - 2);
}

function updateRollbackButton() {
    const btn = document.getElementById("btn-rollback");
    if (btn) btn.disabled = storyHistory.length < 2;
    updateToolbarRelevance();
}

// true while a node's lines are still fading in, so a click can fast-forward
// the reveal instead of advancing the story
let textRevealing = false;

// pending auto-follow of a linear node's only choice; cancelled the moment
// the reader interacts so it never races their own click
let autoAdvanceTimer = null;

function cancelAutoAdvance() {
    if (autoAdvanceTimer) {
        clearTimeout(autoAdvanceTimer);
        autoAdvanceTimer = null;
    }
}

// auto reading (design 4.5): everywhere autoAdvance would wait, the mode
// waits config.autoAdvance, or one second when the author set none.
// `autoAdvance: false` in config opts the story out of pacing auto-follow
// entirely (structural pops below use their own fallback delay)
function autoDelay() {
    if (config.autoAdvance === false) return null;
    const configured = Number(config.autoAdvance) || 0;
    if (settings.autoRead && configured <= 0) return 1000;
    return configured;
}
function structuralDelay() {
    const delay = autoDelay();
    return delay === null ? 800 : delay;
}

// a timed choice's countdown (design 4.5): UI state only, never in the blob,
// so a replay, load or jump simply re-arms it from full
let countdown = null;

function cancelCountdown() {
    if (!countdown) return;
    clearTimeout(countdown.timer);
    if (countdown.bar.isConnected) countdown.bar.remove();
    countdown = null;
}

function scheduleCountdown(ms) {
    if (!countdown) return;
    countdown.timer = setTimeout(fireCountdown, ms);
}

function armCountdown(choice, index, container) {
    cancelCountdown();
    const full = Math.max(0, Number(choice.timeout) * 1000);
    const bar = document.createElement("div");
    bar.className = "choice-timer";
    bar.setAttribute("role", "timer");
    bar.setAttribute("aria-label", "Time left to pick");
    const fill = document.createElement("i");
    fill.style.setProperty("--timer-dur", `${skipMode ? 0 : full}ms`);
    bar.appendChild(fill);
    container.insertBefore(bar, container.firstChild);
    countdown = {
        index,
        // a read-through never waits on a clock: skip drains it at once
        left: skipMode ? 0 : full,
        started: Date.now(),
        paused: false,
        bar,
        fill,
        timer: null,
    };
    // a jump from an open panel arms the clock inside that panel: hold it
    // until the panel clears, like any other pause (design 4.5)
    if (document.querySelector(".panel:not([hidden])") || document.visibilityState !== "visible") {
        pauseCountdown();
    } else {
        scheduleCountdown(countdown.left);
    }
}

function fireCountdown() {
    if (!countdown) return;
    const { index } = countdown;
    cancelCountdown();
    cancelAutoAdvance();
    // a timeout pick freezes its block as a receipt the way every other
    // pick path does: the taken button keeps .selected, the rest grey out
    // from the index the countdown already holds (4.33)
    const button = activeChoiceButtons()[index];
    if (button) {
        button.classList.add("selected");
        unselectChoices();
    }
    applyAndRender({ type: "choice", index, timeout: true });
}

// panels and a hidden tab hold the clock; it resumes when both clear
function pauseCountdown() {
    if (!countdown || countdown.paused) return;
    countdown.paused = true;
    clearTimeout(countdown.timer);
    countdown.left -= Date.now() - countdown.started;
    countdown.fill.style.animationPlayState = "paused";
}

function resumeCountdown() {
    if (!countdown || !countdown.paused) return;
    if (pendingInput) return; // the prompt holds the clock like a panel (4.6)
    if (!settings.timedChoices) {
        cancelCountdown(); // the kill-switch outranks a paused clock
        return;
    }
    countdown.paused = false;
    countdown.started = Date.now();
    countdown.fill.style.animationPlayState = "running";
    scheduleCountdown(Math.max(0, countdown.left));
}

// helper functions
const statusEl = document.getElementById("status");
const statusText = document.getElementById("status-text");
const statusRetry = document.getElementById("status-retry");

// the page used to sit blank whenever a fetch failed, with only a console
// error to explain it
function showStatus(message, retry = null) {
    statusText.textContent = message;
    statusRetry.hidden = !retry;
    statusRetry.onclick = retry;
    statusEl.hidden = false;
}

function hideStatus() {
    statusEl.hidden = true;
}

function error(message) {
    showStatus(message, () => window.location.reload());
    throw new Error(message);
}

// honoured live so a reader can flip the OS setting without reloading
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

// Render the components
async function fadeText(element) {
    const rate = parseFloat(element.dataset.speed);
    // the per-line rate back to its pace factors (textSpeed cancelled out);
    // 0 textSpeed means instant everywhere, never a NaN transition
    const pace = config.textSpeed ? rate / config.textSpeed : 0;
    const fadeDuration = scaledMs(parseFloat(config.fadeDuration)) * pace;
    // the line's budget is rate x characters, never shorter than its fade
    const budget = Math.max(rate * (element.textContent || "").length, fadeDuration);
    const computedOpacity = parseFloat(getComputedStyle(element).opacity) || 1;
    keepView();

    // keep the pacing, drop the animation
    if (motionReduced()) {
        element.style.opacity = computedOpacity;
        await wait(rate * (element.textContent || "").length);
        return;
    }

    element.style.opacity = 0;
    element.style.transition = `opacity ${fadeDuration}ms ease`;
    element.getBoundingClientRect();

    requestAnimationFrame(() => element.style.opacity = computedOpacity);
    await wait(budget);
}

// ---- typewriter reveal (design 4.8) ---------------------------------------
// every character of a line gets its own span, so the reveal is a class flip
// per step: layout and the accessibility tree stay exactly as they were
function wrapChars(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const targets = [];
    while (walker.nextNode()) targets.push(walker.currentNode);
    for (const node of targets) {
        if (!node.nodeValue) continue;
        const frag = document.createDocumentFragment();
        for (const ch of node.nodeValue) {
            const span = document.createElement("span");
            span.className = "tw-char";
            span.textContent = ch;
            frag.appendChild(span);
        }
        node.parentNode.replaceChild(frag, node);
    }
}

// the line ends up holding plain text again, so history, copy and the
// screen reader see the markup the line was built with
function unwrapChars(root) {
    for (const span of [...root.querySelectorAll(".tw-char")]) {
        span.parentNode.replaceChild(document.createTextNode(span.textContent), span);
    }
    root.normalize();
}

async function revealLine(element) {
    lineDone = false; // each line gets its own click-to-finish (4.21)
    const speed = parseFloat(element.dataset.speed);
    // the reader's switch, the author's switch, reduced motion, or a skip
    // already running: the old fade keeps the pacing and drops the animation
    if ((settings.typewriter ?? config.typewriter) === false || motionReduced() || skipMode) {
        await fadeText(element);
        return;
    }

    keepView();
    element.style.transition = "none";
    element.style.opacity = parseFloat(getComputedStyle(element).opacity) || 1;
    wrapChars(element);

    const spans = [...element.querySelectorAll(".tw-char")];
    // the window is rate x characters (design 4.8), spent one at a time;
    // a rate of 0 lands the whole line at once
    const perChar = speed;
    const blipEvery = Number(config.blipInterval) || 60;
    let shown = 0;
    let lastBlip = 0;
    while (shown < spans.length && !skipMode && !lineDone) {
        // nested timers clamp to about 4ms, so a step carries that long's
        // worth of characters and every step still adds up to the window
        const take = perChar > 0 ? Math.max(1, Math.ceil(4 / perChar)) : spans.length;
        const end = Math.min(spans.length, shown + take);
        await wait(take * perChar);
        if (skipMode || lineDone) break;
        if (voiceName && Date.now() - lastBlip >= blipEvery) {
            playSfx(voiceName, settings.blipVolume / 100);
            lastBlip = Date.now();
        }
        for (; shown < end; shown++) spans[shown].classList.add("shown");
    }
    // a skip that landed mid-line unwraps straight to the finished text
    unwrapChars(element);
}

function toMillis(speed) {
    if (speed.endsWith("ms")) {
        return parseFloat(speed.replace("ms", "").trim());
    } else if (speed.endsWith("s")) {
        return 1000 * parseFloat(speed.replace("s", "").trim());
    }
}

function parsePaceMultiplier(pace) {
    if (!pace) {
        return 1;
    }

    pace = pace.replace("pace", "");

    const cleanpace = pace.replace("ms", "").replace("s", "").trim();
    const isNumber = cleanpace !== "" && isFinite(cleanpace);

    if (isNumber) {
        return toMillis(pace) / config.textSpeed;
    }

    return config.paceMultipliers[pace] || 1;
}

function parseColor(color) {
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.fillStyle = color;
    let c = ctx.fillStyle;

    // if hex, convert to r,g,b
    if (c[0] === "#") {
        if (c.length === 4) { // #rgb
            return [
                parseInt(c[1] + c[1], 16),
                parseInt(c[2] + c[2], 16),
                parseInt(c[3] + c[3], 16)
            ];
        }
        return [
            parseInt(c[1] + c[2], 16),
            parseInt(c[3] + c[4], 16),
            parseInt(c[5] + c[6], 16)
        ];
    }

    // if rgb(a)
    const m = c.match(/\d+/g);
    if (m) return m.slice(0, 3).map(Number);

    // fallback to white
    return [255, 255, 255];
}

function contrast(fg, bg) {
    const [r1, g1, b1] = parseColor(fg);
    const [r2, g2, b2] = parseColor(bg);

    const b1v = (r1 * 299 + g1 * 587 + b1 * 114) / 1000;
    const b2v = (r2 * 299 + g2 * 587 + b2 * 114) / 1000;

    return Math.abs(b1v - b2v);
}


function createPOVContainer(pov, state, partpov = null) {
    const povContainer = document.createElement("div");
    const povName = document.createElement("div");
    const colour = povColourFor(state, pov);

    povContainer.classList.add("story-pov");
    if (config.povStyle === "box") {
        povContainer.classList.add("pov-box");
        povContainer.style.borderColor = colour;
        povContainer.style.background = `
            linear-gradient(
                180deg,
                color-mix(in srgb, ${colour} 30%, transparent) 0%,
                color-mix(in srgb, ${colour} 10%, transparent) 100%
            )
        `;
    } else {
        // header style: a coloured heading and a hairline, no box
        povContainer.classList.add("pov-header");
        povContainer.style.borderTopColor = colour;
        povContainer.style.borderBottomColor = `color-mix(in srgb, ${colour} 35%, transparent)`;
    }

    povName.style.color = colour;
    povName.textContent = pov;
    povName.classList.add("pov-name");
    //  we might need to adjust the contrast
    const bgContrast = contrast(colour, getComputedStyle(document.body).backgroundColor);
    if (bgContrast < 60) {
        povName.style.background = `color-mix(in srgb, ${colour} 50%, white)`;
    }

    povContainer.appendChild(povName);
    return povContainer;
}

function caseCheck(pov) {
    if (!pov) { return pov; }
    return config.povCaseInsensitive ? pov.toLowerCase() : pov;
}

function adjustTextColour(obj, bgColour) {
    if (!obj.style.color) {
        if (contrast(bgColour, config.textColour) < 60) {
            obj.style.color = config.darkTextColour;
        }
    }
}

function addNewLine(part, line, pov, lastpov, lastpovcontainer, partpov, state) {
    if (pov) {
        const isPart = caseCheck(pov) === caseCheck(partpov);
        if (isPart) {
            // use the default container
            part.appendChild(line);
            return null;
        } else if (caseCheck(pov) === caseCheck(lastpov)) {
            // out pov hasn't changed
            lastpovcontainer.appendChild(line);
            return lastpovcontainer
        } else {
            // change to a new pov container
            const newpovcontainer = createPOVContainer(pov, state, !isPart ? partpov : null);
            adjustTextColour(line, newpovcontainer.style.background);
            newpovcontainer.appendChild(line);
            part.appendChild(newpovcontainer);
            return newpovcontainer
        }
    } else {
        part.appendChild(line);
        return null;
    }
}

function formatMessage(storypart, messagecontainer, messageObj, lastmsgObj, pov, lastpov, partpov, unsent, messagetitle, state) {
    const povcolour = povColourFor(state, pov);
    const mainPov = caseCheck(pov) === caseCheck(partpov);

    if (!messagecontainer) {
        messagecontainer = document.createElement("div");
        messagecontainer.classList.add("messages");
        storypart.appendChild(messagecontainer);

        if (messagetitle) {
            const titlename = document.createElement("div");
            titlename.textContent = messagetitle;
            titlename.classList.add("message-title")
            messagecontainer.appendChild(titlename)
        }
    }

    if (lastpov && caseCheck(lastpov) === caseCheck(pov) && !unsent) {
        // an unsent bubble never merges into the previous sent one: the
        // pair otherwise reads as one greyed block carrying the dots
        lastmsgObj.classList.add("merge-bottom");
        messageObj.classList.add("merge-top");
    } else {
        // add a name marker!
        const messageAuthor = document.createElement("div");
        messageAuthor.style.color = povcolour;
        messageAuthor.textContent = pov;
        messageAuthor.classList.add("message-author", mainPov ? "left" : "right");
        messagecontainer.appendChild(messageAuthor);
    }
    messageObj.classList.add("message", mainPov ? "left" : "right");
    // every bubble carries its author, so events restyle and quote
    // without re-deriving it (4.39)
    messageObj.dataset.pov = pov;

    if (unsent) {
        messageObj.classList.add("unsent");
        messageObj.style.background = `color-mix(in srgb, ${povcolour} 30%, transparent)`;
    } else {
        messageObj.style.background = povcolour
    }

    // update the text colour if it won't be readable
    adjustTextColour(messageObj, povcolour);

    messagecontainer.appendChild(messageObj);

    return [messagecontainer, messageObj, pov];
}

// ---- messaging lifecycle (design 4.39) -------------------------------------
// the events act on the message the target names - the /target park, else
// the nearest drawn bubble - and rewrite that message's history row from
// the live bubble; nothing here writes state, so replay lands the same

// message names key the typing map case-folded, whatever the pov case
// setting says (4.39)
function fold(name) {
    return (name || "").toLowerCase();
}

// the message an event acts on: a standing /target, else the nearest one;
// "unknown" (a /recap or a vanished target) and a blind nearest skip
// until a fresh draw (4.39)
function eventBubble(ctx) {
    if (ctx.msgTarget === "unknown") return null;
    if (ctx.msgTarget) return ctx.msgTarget;
    if (ctx.msgNearestBlind) return null;
    return ctx.msgChain[ctx.msgChain.length - 1] || null;
}

// the fixed chrome strings are engine constants, not msgids (4.39)
const EDITED_TAG = "(edited)";
const DELETED_LINE = "This message was deleted";

function editedTag() {
    const tag = document.createElement("div");
    tag.className = "msg-tag";
    tag.textContent = EDITED_TAG;
    return tag;
}

// the Delivered/Read tag rides the newest sent message of yours (4.39);
// when it moves, the bubble it left rewrites its row without it
function moveStatusTag(ctx, bubble) {
    const old = ctx.msgStatus;
    if (old) {
        const oldBubble = old.closest(".message");
        old.remove();
        ctx.msgStatus = null;
        if (oldBubble) rewriteEntry(oldBubble);
    }
    const tag = document.createElement("div");
    tag.className = "msg-status";
    tag.textContent = "Delivered";
    bubble.appendChild(tag);
    ctx.msgStatus = tag;
}

// every event rewrites its message's row from the live bubble, and an
// open transcript repaints behind it (4.39)
function rewriteEntry(bubble) {
    const entry = bubble._hist;
    if (!entry) return;
    entry.html = bubble.innerHTML;
    refreshHistoryList();
}

// the payload after an event's marker, read as prose: inline markup,
// {subs} and the translation table exactly as on a /note line (4.39)
function payloadText(entry, ctx, lineIndex) {
    const marks = newMarks();
    collectTokens([entry.slice(1)], ctx, lineIndex, marks);
    const hit = lookup(keyTokens([entry], ctx, lineIndex).trim());
    return hit !== null ? substVars(hit, ctx.state.vars, ctx.state) : marks.text;
}

// a send resolves its own typing indicator in place, wherever it sits in
// the chain: the bubble flips to sent and the line draws nothing (4.39)
function resolveIndicator(ctx, key, bubble, text) {
    ctx.msgTyping.delete(key);
    bubble.classList.remove("unsent");
    const authorEl = bubble.previousElementSibling;
    if (authorEl && authorEl.classList.contains("typing-author")) {
        authorEl.classList.remove("typing-author");
        authorEl.textContent = bubble.dataset.pov;
    }
    const colour = povColourFor(ctx.state, bubble.dataset.pov);
    bubble.style.background = colour; // the CSS transition carries the swap
    adjustTextColour(bubble, colour);
    if (text.trim()) {
        const body = bubble.querySelector(".msg-text");
        if (body) body.innerHTML = DOMPurify.sanitize(marked.parse(text));
    }
    if (caseCheck(bubble.dataset.pov) === ctx.msgMine) {
        moveStatusTag(ctx, bubble); // first, so the row captures the tag
    }
    const entry = bubble._hist;
    if (entry) {
        entry.html = bubble.innerHTML;
        entry.msg = "sent";
        refreshHistoryList();
    }
}

// an unsent bubble deleted leaves the thread: its author line goes with
// it and the grouping falls back to the message above (4.39)
function vanishBubble(ctx, bubble) {
    const index = ctx.msgChain.indexOf(bubble);
    if (index >= 0) ctx.msgChain.splice(index, 1);
    if (ctx.msgTarget === bubble) ctx.msgTarget = "unknown";
    for (const [key, el] of [...ctx.msgTyping]) {
        if (el === bubble) ctx.msgTyping.delete(key);
    }
    if (ctx.msgStatus && ctx.msgStatus.closest(".message") === bubble) {
        ctx.msgStatus.remove();
        ctx.msgStatus = null;
    }
    const entry = bubble._hist;
    if (entry) {
        entry.html = ""; // the row stays, emptied: a jump restores under it
        refreshHistoryList();
    }
    const prev = bubble.previousElementSibling;
    const next = bubble.nextElementSibling;
    const hadAuthor = Boolean(prev && prev.classList.contains("message-author"));
    const before = hadAuthor ? prev.previousElementSibling : prev;
    bubble.remove();
    if (hadAuthor) prev.remove();
    // the merge bookkeeping the next draw reads falls back to the bubble
    // the vanished one interrupted (4.39)
    if (ctx.lastmessageobj === bubble) {
        ctx.lastmessageobj = ctx.msgChain[ctx.msgChain.length - 1] || null;
        ctx.lastmessagepov = ctx.lastmessageobj
            ? ctx.lastmessageobj.dataset.pov
            : null;
    }
    // the survivors regroup the way formatMessage would have grouped them
    const beforeMsg =
        before && before.classList.contains("message") ? before : null;
    const afterMsg = next && next.classList.contains("message") ? next : null;
    if (beforeMsg && afterMsg && beforeMsg.dataset.pov === afterMsg.dataset.pov) {
        beforeMsg.classList.add("merge-bottom");
        afterMsg.classList.add("merge-top");
        return;
    }
    if (beforeMsg) beforeMsg.classList.remove("merge-bottom");
    if (afterMsg) {
        afterMsg.classList.remove("merge-top");
        const predecessor = afterMsg.previousElementSibling;
        if (!predecessor || !predecessor.classList.contains("message-author")) {
            // its author line left with the indicator, so the run below
            // wears one again
            const author = document.createElement("div");
            const pov = afterMsg.dataset.pov || "";
            author.style.color = povColourFor(ctx.state, pov);
            author.textContent = pov;
            author.classList.add(
                "message-author",
                caseCheck(pov) === caseCheck(ctx.partmessagepov) ? "left" : "right"
            );
            afterMsg.parentElement.insertBefore(author, afterMsg);
        }
    }
}

// a reaction chip: emoji plus the reactor in their pov colour, and the
// same emoji from the same reactor twice is one chip (4.39)
function addReaction(ctx, bubble, who, emoji) {
    const reactor = who || ctx.partmessagepov || "";
    let row = bubble.querySelector(".msg-chips");
    if (!row) {
        row = document.createElement("div");
        row.className = "msg-chips";
        const body = bubble.querySelector(".msg-text");
        if (body) body.after(row);
        else bubble.appendChild(row);
    }
    for (const chip of row.children) {
        if (chip.dataset.who === reactor && chip.dataset.emoji === emoji) return;
    }
    const chip = document.createElement("span");
    chip.className = "msg-chip";
    chip.dataset.who = reactor;
    chip.dataset.emoji = emoji;
    const face = document.createElement("span");
    face.className = "msg-chip-emoji";
    face.textContent = emoji;
    const name = document.createElement("span");
    name.className = "msg-chip-who";
    name.textContent = reactor;
    name.style.color = povColourFor(ctx.state, reactor);
    chip.append(face, name);
    row.appendChild(chip);
}

// the quote block: the quoted author over their text, snapshotted now so
// a later edit or delete of the original never rewrites it (4.39)
function applyReply(ctx, bubble, at) {
    let source = at ? ctx.msgAnchors.get(at) : null;
    if (!source || !source.isConnected) {
        // no anchor named a message: the one before the acted-on bubble
        const index = ctx.msgChain.indexOf(bubble);
        source = index > 0 ? ctx.msgChain[index - 1] : null;
    }
    if (!source) return; // nothing earlier to quote: the check rejected it
    bubble.querySelector(".msg-quote")?.remove();
    const quote = document.createElement("div");
    quote.className = "msg-quote";
    const who = document.createElement("div");
    who.className = "msg-quote-who";
    const pov = source.dataset.pov || "";
    who.textContent = pov;
    who.style.color = povColourFor(ctx.state, pov);
    const text = document.createElement("div");
    text.className = "msg-quote-text";
    const body = source.querySelector(".msg-text");
    text.innerHTML = body ? body.innerHTML : source.innerHTML;
    quote.append(who, text);
    bubble.prepend(quote);
}

// /recap [n]: the last n sent rows of the session's log, oldest first,
// redrawn as bubbles at the head of the thread; the copies flag recap so
// a later recap never samples its own (4.39)
async function drawRecap(count, ctx) {
    const samples = storyHistory.filter(
        entry => entry.msg === "sent" && !entry.recap && entry.html
    ).slice(-count);
    if (!samples.length) return;
    if (!ctx.messagescontainer) {
        ctx.messagescontainer = document.createElement("div");
        ctx.messagescontainer.classList.add("messages");
        const title = t(ctx.messagetitle || ctx.messageparttitle);
        if (title) {
            const head = document.createElement("div");
            head.textContent = title;
            head.classList.add("message-title");
            ctx.messagescontainer.appendChild(head);
        }
        (ctx.partpovcontainer || ctx.storyPart).appendChild(
            ctx.messagescontainer
        );
    }
    // insert before the first real bubble, so the copies sit at the head
    const head =
        [...ctx.messagescontainer.children].find(el =>
            el.classList.contains("message")
        ) || null;
    for (const sample of samples) {
        const bubble = document.createElement("div");
        const pov = sample.pov || "";
        bubble.className = `message ${
            caseCheck(pov) === caseCheck(ctx.partmessagepov) ? "left" : "right"
        }`;
        bubble.dataset.pov = pov;
        bubble.style.background = povColourFor(ctx.state, pov);
        adjustTextColour(bubble, bubble.style.background);
        bubble.innerHTML = DOMPurify.sanitize(sample.html);
        ctx.messagescontainer.insertBefore(bubble, head);
        const entry = await recordLine(bubble.innerHTML, pov, ctx);
        if (entry) {
            entry.msg = "sent";
            entry.recap = true;
        }
        bubble.dataset.speed = ctx.partPace * config.textSpeed;
        await revealLine(bubble);
    }
    // recap copies land like any other message: no view yank (4.39)
    if (!atBottom) showNewMessages();
}

// one of the seven line events (4.39): it draws no line of its own, so
// the first token picks this path ahead of the exclusive-marker branch
async function renderMessagingEvent(entry, ctx, lineIndex) {
    const token = entry[0];
    switch (token.k) {
        case "target": {
            const anchor = ctx.msgAnchors.get(token.at);
            // a name no anchor holds, or one that drew no message, leaves
            // the target where it stood (4.39)
            if (anchor !== undefined && anchor !== null && anchor.isConnected) {
                ctx.msgTarget = anchor;
            }
            return false;
        }
        case "recap":
            // the copies sample outside the walk, so the nearest and the
            // target go unknown exactly like a branch merge: later events
            // no-op until a fresh message re-establishes them (4.39)
            ctx.msgTarget = "unknown";
            ctx.msgNearestBlind = true;
            await drawRecap(Number(token.v) || 2, ctx);
            return true;
        case "read": {
            const tag = ctx.msgStatus;
            if (tag && tag.isConnected) {
                tag.textContent = "Read";
                tag.classList.add("read");
            }
            return false;
        }
        case "react": {
            const bubble = eventBubble(ctx);
            if (
                !bubble ||
                !bubble.isConnected ||
                bubble.classList.contains("unsent") ||
                bubble.classList.contains("deleted")
            ) {
                return false; // only a sent message takes a reaction
            }
            addReaction(ctx, bubble, token.who, token.v);
            rewriteEntry(bubble);
            return false;
        }
        case "reply": {
            const bubble = eventBubble(ctx);
            if (!bubble || !bubble.isConnected) return false;
            applyReply(ctx, bubble, token.at);
            rewriteEntry(bubble);
            return false;
        }
        case "edit": {
            const bubble = eventBubble(ctx);
            if (
                !bubble ||
                !bubble.isConnected ||
                bubble.classList.contains("unsent") ||
                bubble.classList.contains("deleted")
            ) {
                return false;
            }
            const text = payloadText(entry, ctx, lineIndex);
            let body = bubble.querySelector(".msg-text");
            if (!body) {
                body = document.createElement("div");
                body.className = "msg-text";
                bubble.prepend(body);
            }
            body.innerHTML = DOMPurify.sanitize(marked.parse(text));
            bubble.querySelector(".msg-tag")?.remove();
            const tag = editedTag();
            const status = bubble.querySelector(".msg-status");
            if (status) status.before(tag);
            else bubble.appendChild(tag);
            rewriteEntry(bubble);
            return false;
        }
        case "delete": {
            const bubble = eventBubble(ctx);
            if (!bubble || !bubble.isConnected) return false;
            if (bubble.classList.contains("unsent")) {
                // it never went out, so it leaves the thread entirely; a
                // tombstone text with it was a build error (4.39)
                vanishBubble(ctx, bubble);
                return false;
            }
            if (bubble.classList.contains("deleted")) return false;
            const tombstone = payloadText(entry, ctx, lineIndex).trim();
            const status = bubble.querySelector(".msg-status");
            bubble.innerHTML = tombstone
                ? DOMPurify.sanitize(marked.parse(tombstone))
                : DELETED_LINE;
            if (status) bubble.appendChild(status); // the receipt survives
            bubble.classList.add("deleted");
            bubble.style.background = "";
            bubble.style.color = "";
            rewriteEntry(bubble);
            return false;
        }
    }
    return false;
}

function updateWeather(weather) {
    if (weather) {
        const type = weather.toLowerCase();
        const newWeather = type === "clear" || type === "none" ? "" : `weather-${type}`;
        weatherCanvas.className = newWeather;
    }
}

function updateBackground(colour, mode) {
    if (colour) {
        // design 4.13: every write states its own transition, so a cut never
        // leaks into the next fade; reduced motion always cuts
        const instant = mode === "cut" || motionReduced();
        document.body.style.transition = instant
            ? "none"
            : `all ${scaledMs(parseFloat(config.backgroundTransitionTime))}ms ease`;
        document.body.style.background = colour.replace("reset", config.backgroundColour);
        // update text to make it readable too
        storyContainer.style.color = contrast(config.textColour, colour) > 60 ? config.textColour : config.darkTextColour;
    }
}

// ---- background image ---------------------------------------------------
const sceneImage = document.getElementById("scene-image");
// the same picture as an Image object, kept loaded so captureStage can
// raster it into a save thumbnail without waiting on a fetch (4.4)
const scenePic = new Image();
let appliedImage = null;

// absent keeps whatever is showing, matching how background colours behave;
// "none" is how a node clears it
function updateImage(image) {
    if (!image) return;

    if (image === "none" || image === "reset") {
        appliedImage = null;
        sceneImage.style.opacity = 0;
        return;
    }
    if (image === appliedImage) return;
    appliedImage = image;

    if (motionReduced()) {
        sceneImage.style.backgroundImage = `url("images/${image}")`;
        scenePic.src = `images/${image}`;
        sceneImage.style.opacity = 1;
        return;
    }

    // fade out, swap at the bottom, fade back in
    sceneImage.style.opacity = 0;
    const wait = scaledMs(parseFloat(config.fadeDuration) || 400);
    setTimeout(() => {
        if (appliedImage !== image) return; // superseded meanwhile
        sceneImage.style.backgroundImage = `url("images/${image}")`;
        scenePic.src = `images/${image}`;
        sceneImage.style.opacity = 1;
    }, wait);
}

// ---- sprite stage (design 4.7) --------------------------------------------
// display commands only: every render either appends to the view an earlier
// render built or replays from step 0 after clearView() empties the layer, so
// the stage is a pure function of the path and the state blob carries none of it
const spriteLayer = document.getElementById("sprite-layer");
const SPRITE_SLOTS = ["left", "center", "right"];
// name -> { img, file }; the entry survives a /hide so a re-show keeps the
// face it last had
const stageSprites = new Map();
// design 4.13: the entry style every later /show inherits; display state, so
// a replay rebuilds it from step zero and the wipe drops it
let spriteEntry = "off";

function ensureSprite(name) {
    let entry = stageSprites.get(name);
    if (!entry) {
        const img = document.createElement("img");
        img.className = "sprite";
        img.alt = "";
        img.setAttribute("aria-hidden", "true");
        spriteLayer.appendChild(img);
        entry = { img, file: null };
        stageSprites.set(name, entry);
    }
    return entry;
}

// the last picture-bearing marker wins; /show only supplies the default face
// when the sprite has never had one. A picture that fails to load keeps the
// one already showing rather than flashing a broken image
function setSpritePicture(entry, file) {
    if (!file || file === entry.file) return;
    entry.file = file;
    const apply = () => {
        if (entry.file === file) entry.img.src = `sprites/${file}`;
    };
    if (entry.img.getAttribute("src")) {
        const probe = new Image();
        probe.onload = apply;
        probe.src = `sprites/${file}`;
        return;
    }
    apply();
}

function showSprite(token) {
    const entry = ensureSprite(token.v);
    const slot = SPRITE_SLOTS.includes(token.pos) ? token.pos : "center";
    entry.img.className = `sprite ${slot}${entry.flipped ? " flipped" : ""}`;
    setSpritePicture(entry, entry.file || token.file);
    entry.img.style.opacity = "1";
    entry.img.style.filter = spriteGlow(); // the stage wears the accent (4.14)
    // design 4.13: a pending zoom rides this show, otherwise the /move entry
    // style slides the picture in from off-screen, measured from its slot
    if (entry.zoomNext) {
        entry.zoomNext = false;
        if (!motionReduced() && !skipMode) playZoom(entry.img);
    } else if (spriteEntry !== "off" && !motionReduced() && !skipMode) {
        entry.img.classList.remove("entering");
        const rect = entry.img.getBoundingClientRect();
        const dx =
            spriteEntry === "left"
                ? -(rect.right + 12)
                : window.innerWidth - rect.left + 12;
        entry.img.style.setProperty("--enter-tx", `${dx}px`);
        void entry.img.offsetWidth; // restart an animation still mid-flight
        entry.img.classList.add("entering");
    }
}

function exprSprite(token) {
    setSpritePicture(ensureSprite(token.v), token.file);
}

function hideSprite(name) {
    if (name === "all") {
        for (const entry of stageSprites.values()) entry.img.style.opacity = "0";
        return;
    }
    const entry = stageSprites.get(name);
    if (entry) entry.img.style.opacity = "0";
}

// ---- juice (design 4.13) -------------------------------------------------
// /flip's verb from config.yaml: mirror toggles a persistent scaleX(-1),
// scale plays a zoom-pop instead, none makes /flip a no-op
function flipMode() {
    const mode = String(config.flip || "mirror").toLowerCase();
    return ["mirror", "scale", "none"].includes(mode) ? mode : "mirror";
}

function playZoom(img) {
    img.classList.remove("zooming");
    void img.offsetWidth;
    img.classList.add("zooming");
}

function flipSprite(name) {
    const entry = ensureSprite(name);
    const mode = flipMode();
    if (mode === "none") return;
    if (mode === "scale") {
        // motion, so it stands down with reduced motion and skip-read; a
        // sprite that is off stage carries the zoom to its next /show
        if (motionReduced() || skipMode) return;
        if (entry.img.style.opacity === "1") playZoom(entry.img);
        else entry.zoomNext = true;
        return;
    }
    entry.flipped = !entry.flipped;
    entry.img.classList.toggle("flipped", entry.flipped);
}

let shakeTimer = null;
function screenShake(px) {
    if (motionReduced() || skipMode) return;
    const fallback = Number.isFinite(parseFloat(config.shakeScale))
        ? parseFloat(config.shakeScale)
        : 9;
    const amp = Math.min(60, Math.max(0, px == null ? fallback : px));
    if (!amp) return;
    document.body.style.setProperty("--shake-scale", `${amp}px`);
    document.body.classList.remove("screen-shake");
    void document.body.offsetWidth; // restart a shake still mid-rattle
    document.body.classList.add("screen-shake");
    clearTimeout(shakeTimer);
    shakeTimer = setTimeout(
        () => document.body.classList.remove("screen-shake"),
        350,
    );
}

function screenFlash(colour) {
    if (motionReduced() || skipMode) return;
    const flash = document.createElement("div");
    flash.className = "screen-flash";
    flash.style.background = colour;
    document.body.appendChild(flash);
    const dur = scaledMs(parseFloat(config.fadeDuration) || 400);
    setTimeout(() => flash.remove(), dur);
}


// ---- audio --------------------------------------------------------------
// two elements so a track change can crossfade instead of cutting
const bgmTracks = [new Audio(), new Audio()];
let bgmIndex = 0;
let musicName = null;
// a second pair for the ambience bed (design 4.24): one crossfade, one bus
const ambTracks = [new Audio(), new Audio()];
let ambIndex = 0;
let ambienceName = null;
const sfxCache = new Map();

// values that mean "turn it off" rather than naming a file (patterns.CLEAR_VALUES)
const CLEAR_VALUES = new Set(["none", "reset", "clear"]);
// design 4.8: the blip the lines tap while they type; display state, so a
// clearView wipe drops it and the markers rebuild it from step zero
let voiceName = null;

// ---- scene atmosphere (design 4.14) ---------------------------------------
// three dials a node can wear: a lighting wash over the page, the accent
// every highlighted edge shares, and the cinematic frame. All display state:
// clearView wipes them and the markers/frontmatter rebuild from step zero
let atmosphere = null; // the wash colour, null = clear
let atmosphereStrength = 1; // 0 clear .. 1 the natural ATMOSPHERE_MAX
let accent = null; // the highlight colour, null = the theme default
let accentStrength = 1; // 0 faded .. 1 full
let cinemaBars = false; // the letterbox frame
// the clear words patterns.CLEAR_WORDS wear, plus the markers' `off` and the
// `false` yaml hands back when frontmatter writes `off` or `no`
const SCENE_CLEAR = new Set([...CLEAR_VALUES, "off", "false"]);
// the wash's natural strength in %: capped so 4.1's contrast pairs keep
// their AA margin underneath it
const ATMOSPHERE_MAX = 45;

// one detached probe reads any authored colour back as rgb(): keyword, hex
// or garbage the browser rejects (which answers null here)
let colourProbe = null;
function colourRgb(colour) {
    try {
        if (!colourProbe) {
            colourProbe = document.createElement("span");
            colourProbe.style.display = "none";
            document.body.appendChild(colourProbe);
        }
        colourProbe.style.color = "#010203";
        const before = getComputedStyle(colourProbe).color;
        colourProbe.style.color = String(colour);
        let after = getComputedStyle(colourProbe).color;
        if (after === before && String(colour).toLowerCase() !== "#010203") {
            // the write bounced; a second seed tells a rejected colour from
            // one that legitimately equals the first seed
            colourProbe.style.color = "#040506";
            colourProbe.style.color = String(colour);
            after = getComputedStyle(colourProbe).color;
            if (after === "rgb(4, 5, 6)") return null;
        }
        const hit = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(after || "");
        return hit ? [Number(hit[1]), Number(hit[2]), Number(hit[3])] : null;
    } catch {
        return null;
    }
}

// a mood term over the live state: `name`, `name op name` or `name op
// number`; scene_values rejects anything else at build time
function evalMood(term, state) {
    const atom = raw => {
        if (/^-?\d+(\.\d+)?$/.test(raw)) return Number(raw);
        if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(raw)) return null;
        const value = state && state.vars ? Number(state.vars[raw]) : NaN;
        return Number.isFinite(value) ? value : null;
    };
    const parts = String(term).trim().split(/\s+/);
    if (parts.length === 1) return atom(parts[0]);
    if (parts.length !== 3 || parts[1].length !== 1 || !"+-*/".includes(parts[1])) {
        return null;
    }
    const a = atom(parts[0]);
    const b = atom(parts[2]);
    if (a === null || b === null) return null;
    switch (parts[1]) {
        case "+":
            return a + b;
        case "-":
            return a - b;
        case "*":
            return a * b;
        default:
            return b === 0 ? null : a / b;
    }
}

// the strength a term asks for: clamped 0..1, clear words back to the
// natural full, null when it cannot evaluate (the dial stays where it was)
function moodStrength(term, state) {
    const text = String(term || "").trim();
    if (SCENE_CLEAR.has(text.toLowerCase())) return 1;
    const value = evalMood(text, state);
    return value === null ? null : Math.max(0, Math.min(1, value));
}

function applyAtmosphere() {
    const layer = document.getElementById("atmosphere");
    if (!layer) return;
    const rgb = atmosphere ? colourRgb(atmosphere) : null;
    const alpha = Math.round(ATMOSPHERE_MAX * atmosphereStrength) / 100;
    layer.style.backgroundColor =
        !rgb || alpha <= 0 ? "transparent" : `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${alpha})`;
}

// the accent at its mood: full strength is the colour as authored
function accentColour() {
    if (accentStrength >= 1) return accent;
    const rgb = colourRgb(accent);
    return rgb ? `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${accentStrength})` : accent;
}

// the stage wears the accent as a glow that grows with the mood (4.14)
function spriteGlow() {
    if (!accent || accentStrength <= 0) return "";
    const rgb = colourRgb(accent);
    if (!rgb) return "";
    const px = Math.round(accentStrength * 14);
    return px > 0 ? `drop-shadow(0 0 ${px}px rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]}))` : "";
}

function applyAccent() {
    const value = accent ? accentColour() : config.accentColour || "#c4b5fd";
    document.documentElement.style.setProperty("--accent", value);
    syncAccentText(value); // the ink follows whichever accent is live (4.33)
    const glow = spriteGlow();
    document.querySelectorAll("#sprite-layer .sprite").forEach(s => {
        s.style.filter = glow;
    });
}

function applyBars() {
    const frame = document.getElementById("cinema-bars");
    if (frame) frame.classList.toggle("on", cinemaBars);
}

// the wash colour a /time label asks for, by hour: dawn grey-blue, pale
// morning, slate afternoon, indigo dusk, midnightblue night; a word label
// (dawn, noon, nightfall) maps to its hour, anything else keeps the wash
function atmosphereForTime(label) {
    const text = String(label || "").toLowerCase();
    let hour = null;
    const clock = /(\d{1,2})(?::\d{2})?\s*(am|pm)?\b/.exec(text);
    if (clock) {
        hour = Number(clock[1]) % 24;
        if (clock[2] && hour < 13) hour = (hour % 12) + (clock[2] === "pm" ? 12 : 0);
    }
    if (hour === null) {
        const words = [["midnight", 0], ["dawn", 6], ["morning", 9], ["noon", 12], ["afternoon", 15], ["evening", 19], ["night", 22]];
        for (const [word, h] of words) {
            if (text.includes(word)) { hour = h; break; }
        }
    }
    if (hour === null) return null;
    if (hour < 5) return "midnightblue";
    if (hour < 8) return "slateblue";
    if (hour < 12) return "lightsteelblue";
    if (hour < 17) return "slateblue";
    if (hour < 19) return "indigo";
    return "midnightblue";
}

function applyTimeAtmosphere(label) {
    const colour = atmosphereForTime(label);
    if (!colour) return;
    atmosphere = colour;
    applyAtmosphere();
}

// a node's frontmatter scene keys (design 4.14): each dial applies when its
// key is present and otherwise keeps whatever the path has built up
function applySceneKeys(variant, state) {
    if (variant.atmosphere !== undefined) {
        atmosphere = SCENE_CLEAR.has(String(variant.atmosphere).toLowerCase())
            ? null
            : variant.atmosphere;
    }
    if (variant.atmosphermood !== undefined) {
        const wash = moodStrength(variant.atmosphermood, state);
        if (wash !== null) atmosphereStrength = wash;
    }
    if (variant.accent !== undefined) {
        accent = SCENE_CLEAR.has(String(variant.accent).toLowerCase()) ? null : variant.accent;
    }
    if (variant.accentmood !== undefined) {
        const tint = moodStrength(variant.accentmood, state);
        if (tint !== null) accentStrength = tint;
    }
    if (variant.bars !== undefined) cinemaBars = !!variant.bars;
    applyAtmosphere();
    applyAccent();
    applyBars();
}

for (const track of bgmTracks) track.loop = true;
for (const track of ambTracks) track.loop = true;

// setInterval rather than rAF: the story flow never waits on this, and a
// fade that depends on frames stalling would leave the volume wherever it was
function fadeAudio(el, to, ms, after = null) {
    const from = el.volume;
    const steps = Math.max(1, Math.round(ms / 50));
    const token = (el._fadeToken = (el._fadeToken || 0) + 1);
    let step = 0;
    const timer = setInterval(() => {
        if (el._fadeToken !== token) {
            clearInterval(timer);
            return;
        }
        step++;
        el.volume = Math.min(1, from + (to - from) * (step / steps));
        if (step >= steps) {
            clearInterval(timer);
            el.volume = to;
            if (after) after();
        }
    }, 50);
}

function updateMusic(track) {
    if (!track) return; // no music on this node: keep playing what is there

    if (track === musicName) return;

    const outgoing = bgmTracks[bgmIndex];
    fadeAudio(outgoing, 0, 400, () => outgoing.pause());

    if (track === "none" || track === "reset") {
        musicName = null;
        return;
    }

    musicName = track;
    bgmIndex = 1 - bgmIndex;
    const incoming = bgmTracks[bgmIndex];
    incoming.src = `audio/${track}`;
    incoming.volume = 0;
    // autoplay needs a gesture; readers arriving on a shared link may not
    // have given one yet, so this is allowed to fail quietly
    incoming.play().catch(() => {});
    fadeAudio(incoming, musicVolume(), 400);
}

function stopMusic() {
    musicName = null;
    for (const track of bgmTracks) fadeAudio(track, 0, 300, () => track.pause());
}

// the sound bed (design 4.24): line state like /weather, crossfaded like
// music; stop words fade it out, anything else starts or swaps it
function updateAmbience(track) {
    if (!track) return; // no word on this line: keep the bed that is there
    if (track === ambienceName) return;

    const outgoing = ambTracks[ambIndex];
    fadeAudio(outgoing, 0, 400, () => outgoing.pause());

    if (CLEAR_VALUES.has(track.toLowerCase())) {
        ambienceName = null;
        return;
    }

    ambienceName = track;
    ambIndex = 1 - ambIndex;
    const incoming = ambTracks[ambIndex];
    incoming.src = `audio/${track}`;
    incoming.volume = 0;
    // the same autoplay bargain as music: a shared link may not have a
    // gesture yet, so this is allowed to fail quietly
    incoming.play().catch(() => {});
    fadeAudio(incoming, musicVolume(), 400);
}

function stopAmbience() {
    ambienceName = null;
    for (const track of ambTracks) fadeAudio(track, 0, 300, () => track.pause());
}

function playSfx(name, scale = 1) {
    let el = sfxCache.get(name);
    if (!el) {
        el = new Audio(`audio/${name}`);
        sfxCache.set(name, el);
    }
    el.volume = musicVolume() * scale; // the blip dial rides under master (4.32)
    el.currentTime = 0;
    el.play().catch(() => {});
}

function musicVolume() {
    return settings.muted ? 0 : settings.volume;
}

function updateEffect(effectType, value) {
    const fadeTime = parseFloat(config.effectTransitionTime) || 2000;
    effectOverlay.style.transition = `--focus-size ${fadeTime}ms ease`;

    switch (effectType) {
        case "focus": {
            const percent = parseFloat(value.replace("reset", "100").replace("%", ""));
            effectOverlay.style.setProperty("--focus-size", `${percent}%`);
            break;
        }
        default:
            // reset all effects
            effectOverlay.style.setProperty("--focus-size", "105%");
            updateBackground("reset");
            break;
    }
}

// ---- token rendering (design 2.1/2.3) -------------------------------------
// the build already decided what is a marker and what is text; the renderer
// only evaluates conditions, picks alt branches, and draws what is left

// whole-line markers the lexer keeps exclusive: they never emit text
const EXCLUSIVE_MARKERS = new Set([
    "pause", "focus", "effectReset", "background", "weather", "sfx", "ambience",
    "messageTitle", "anchor", "show", "expr", "hide", "voice", "move", "flip",
    "shake", "flash", "atmosphere", "atmosphereMood", "accent", "accentMood",
    "bars",
]);

// the messaging events join the exclusive set's no-line rule, but their
// payload rides beside the mk, so the first token picks their path ahead
// of the length-1 branch (4.39)
const MESSAGE_EVENTS = new Set([
    "edit", "delete", "react", "reply", "target", "recap", "read",
]);

async function runMarker(token, ctx) {
    switch (token.k) {
        case "messageTitle":
            ctx.messagetitle = token.v;
            break;
        case "anchor":
            // each anchor records the message drawn immediately before it,
            // or nothing when the thread had none - or when a recap left
            // the nearest unknown (4.39)
            ctx.msgAnchors.set(
                token.v,
                ctx.msgNearestBlind
                    ? null
                    : ctx.msgChain[ctx.msgChain.length - 1] || null
            );
            break;
        case "pause":
            await wait(toMillis(token.v));
            break;
        case "focus":
            updateEffect("focus", token.v);
            break;
        case "effectReset":
            updateEffect("effectReset", token.v);
            break;
        case "background":
            updateBackground(token.v, token.m);
            break;
        case "weather":
            updateWeather(token.v);
            break;
        case "sfx":
            playSfx(token.v);
            break;
        case "ambience":
            updateAmbience(token.v);
            break;
        case "voice":
            // "none" (and its synonyms) turn the blip off again
            voiceName = CLEAR_VALUES.has(token.v.toLowerCase()) ? null : token.v;
            break;
        case "show":
            showSprite(token);
            break;
        case "expr":
            exprSprite(token);
            break;
        case "hide":
            hideSprite(token.v);
            break;
        case "move":
            spriteEntry = token.v;
            break;
        case "flip":
            flipSprite(token.v);
            break;
        case "shake":
            screenShake(token.v);
            break;
        case "flash":
            screenFlash(token.v);
            break;
        case "atmosphere":
            // design 4.14: display state, the clear words wash it away
            atmosphere = SCENE_CLEAR.has(String(token.v).toLowerCase()) ? null : token.v;
            applyAtmosphere();
            break;
        case "atmosphereMood": {
            const wash = moodStrength(token.v, ctx.state);
            if (wash !== null) {
                atmosphereStrength = wash;
                applyAtmosphere();
            }
            break;
        }
        case "accent":
            accent = SCENE_CLEAR.has(String(token.v).toLowerCase()) ? null : token.v;
            applyAccent();
            break;
        case "accentMood": {
            const tint = moodStrength(token.v, ctx.state);
            if (tint !== null) {
                accentStrength = tint;
                applyAccent();
            }
            break;
        }
        case "bars":
            cinemaBars = !SCENE_CLEAR.has(String(token.v).toLowerCase());
            applyBars();
            break;
    }
}

// one line's worth of state while its token stream is walked; first marker of
// each kind wins, matching how the old extractor consumed a raw line
function newMarks() {
    return {
        text: "",
        colour: null,
        pace: null,
        effects: [],
        pov: null,
        message: null,
        unsent: null,
        sheet: null, // design 4.23/4.26: the sheet kind the line joins
        journal: false, // design 4.26: the line is a journal entry, not prose
        // messaging lifecycle (design 4.39)
        messageDeleted: null, // the name a flashback tombstone speaks as
        image: null, // the picture riding inside the bubble
        edited: false, // the line tags its own message (edited)
        divider: null, // a /day or /time label, drawn as its own line
    };
}

function collectToken(token, ctx, lineIndex, marks) {
    switch (token.t) {
        case "lit":
            marks.text += token.v;
            break;
        case "var":
            // unknown names stay visible as {name}, the old renderer's contract
            marks.text += token.name in ctx.state.vars
                ? formatVar(ctx.state.vars[token.name])
                : `{${token.name}}`;
            break;
        case "if": {
            const branch = evalCond(token.cond, ctx.state) ? token.then : token.else;
            collectTokens(branch, ctx, lineIndex, marks);
            break;
        }
        case "alt": {
            const branch = pickAltBranch(token, ctx.state, ctx.nodeId, ctx.visitNumber, lineIndex);
            collectTokens(branch, ctx, lineIndex, marks);
            break;
        }
        case "mk":
            if (token.k === "colour" && marks.colour === null) marks.colour = token.v;
            else if (token.k === "pace" && marks.pace === null) marks.pace = token.v;
            else if (token.k === "effect") marks.effects.push(token.v);
            else if (token.k === "pov" && marks.pov === null) marks.pov = token.v;
            else if (token.k === "message" && marks.message === null) marks.message = token.v;
            else if (token.k === "messageUnsent" && marks.unsent === null) marks.unsent = token.v;
            else if (token.k === "messageDeleted" && marks.messageDeleted === null) marks.messageDeleted = token.v;
            else if (token.k === "image" && marks.image === null) marks.image = token.v;
            else if (token.k === "edited") marks.edited = true;
            else if ((token.k === "day" || token.k === "time") && marks.divider === null) marks.divider = token.k;
            else if (["letter", "handwriting", "note", "aside"].includes(token.k) && marks.sheet === null) {
                marks.sheet = token.k; // design 4.23/4.26: first marker wins
            } else if (token.k === "journal" && !marks.journal && marks.sheet === null) {
                marks.journal = true; // design 4.26: first annotation wins the line
            }
            break;
    }
}

function collectTokens(entries, ctx, lineIndex, marks) {
    for (const entry of entries) {
        if (entry.length === 1 && entry[0].t === "if") {
            // block form nested inside a line: only the taken branch counts
            const branch = evalCond(entry[0].cond, ctx.state) ? entry[0].then : entry[0].else;
            collectTokens(branch, ctx, lineIndex, marks);
            continue;
        }
        for (const token of entry) collectToken(token, ctx, lineIndex, marks);
    }
}

// ---- inline text input (design 4.6) ---------------------------------------
// the reveal parks on an /input line until the reader answers; a value the
// blob already holds prints as plain text and never asks a second time
let pendingInput = null;

function cancelPendingInput() {
    if (!pendingInput) return;
    const { resolve } = pendingInput;
    pendingInput = null;
    resolve(null);
}

// the answer, drawn like any other line so a replay and a live pass leave
// the same text in the same place
async function drawInputValue(value, ctx) {
    if (!value || ctx.generation !== renderGeneration) return;
    const storyLine = document.createElement("div");
    storyLine.className = "story-line";
    storyLine.textContent = value;
    ctx.messagescontainer = null;
    ctx.lastmessageobj = null;
    ctx.lastmessagepov = null;
    ctx.messagetitle = null;
    closeSheet(ctx); // the answer is plain prose, so it closes any sheet (4.23)
    ctx.lastpovcontainer = addNewLine(
        ctx.partpovcontainer || ctx.storyPart,
        storyLine,
        ctx.partpov,
        ctx.lastpov,
        ctx.lastpovcontainer,
        ctx.partpov,
        ctx.state
    );
    ctx.lastpov = ctx.partpov;
    storyLine.dataset.speed = ctx.partPace * config.textSpeed;
    await fadeText(storyLine);
    // recorded once the answer is on screen, like any other line (4.4 P12)
    await recordLine(storyLine.innerHTML, ctx.partpov, ctx);
}

async function renderInputEntry(token, ctx) {
    const name = token.var;
    if (Object.prototype.hasOwnProperty.call(ctx.state.vars, name)) {
        // replay, Back, load, shared link: the blob already answered (4.6)
        await drawInputValue(String(ctx.state.vars[name]), ctx);
        return;
    }
    // skip has nothing to wait out here and no value to invent (4.6)
    skipMode = false;
    cancelAutoAdvance();
    pauseCountdown();

    const wrap = document.createElement("div");
    wrap.className = "input-prompt";
    const field = document.createElement("input");
    field.type = "text";
    field.className = "input-field";
    field.maxLength = 64;
    field.autocomplete = "off";
    field.spellcheck = false;
    field.setAttribute("aria-label", "Your answer");
    const confirm = document.createElement("button");
    confirm.type = "button";
    confirm.className = "input-confirm";
    confirm.textContent = "Confirm";
    wrap.append(field, confirm);
    (ctx.partpovcontainer || ctx.storyPart).appendChild(wrap);
    field.focus();
    keepView();

    const wasRevealing = textRevealing;
    textRevealing = false; // the wait is over: clicks must reach the field
    const answer = await new Promise(resolve => {
        pendingInput = { resolve, field };
        const settle = () => {
            if (!pendingInput) return;
            pendingInput = null;
            wrap.remove();
            resolve(field.value);
        };
        confirm.addEventListener("click", settle);
        field.addEventListener("keydown", e => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            settle();
        });
    });
    // a wipe while the field was up owns the reveal state now (4.6)
    if (ctx.generation === renderGeneration) textRevealing = wasRevealing;
    if (answer === null || ctx.generation !== renderGeneration) return;

    const value = answer.trim().slice(0, 64);
    // the live state drives the next transition; the snapshots from this step
    // on are what a jump or a Back restores - both keep the answer
    currentState.vars[name] = value;
    ctx.state.vars[name] = value;
    for (let i = ctx.stepIndex; i < stepStates.length; i++) {
        if (stepStates[i]) stepStates[i].vars[name] = value;
    }
    // rewrite the current entry so a refresh keeps the answer without
    // adding a Back stop of its own
    const url = new URL(window.location);
    url.searchParams.set("state", encodeState(currentState));
    window.history.replaceState(null, "", url);
    if (ctx.generation === renderGeneration && !document.querySelector(".panel:not([hidden])")) {
        resumeCountdown(); // a panel that stayed open keeps holding the clock
    }
    await drawInputValue(value, ctx);
}

// a paper sheet ends when a drawn line arrives without its marker (4.23);
// the element stays in the view, only the grouping state resets
function closeSheet(ctx) {
    ctx.sheet = null;
    ctx.sheetKind = null;
}

async function renderLineTokens(entry, ctx, lineIndex) {
    // a messaging event runs against the thread and draws no line of its
    // own; the payload rides beside the mk, so the first token decides (4.39)
    if (entry[0] && entry[0].t === "mk" && MESSAGE_EVENTS.has(entry[0].k)) {
        return renderMessagingEvent(entry, ctx, lineIndex);
    }
    // a whole-line marker runs its command and emits no text
    if (entry.length === 1 && entry[0].t === "mk" && EXCLUSIVE_MARKERS.has(entry[0].k)) {
        await runMarker(entry[0], ctx);
        return false;
    }
    // line effects already ran at entry; they never draw
    if (entry.length === 1 && entry[0].t === "fx") return false;
    // design 4.6: the /input line asks, or prints the answer the blob holds
    if (entry.length === 1 && entry[0].t === "input") {
        await renderInputEntry(entry[0], ctx);
        return true;
    }

    const marks = newMarks();
    let isEcho = false;
    if (entry.length === 1 && entry[0].t === "echo") {
        // the response echo: brackets around the standing pick's label, or
        // nothing at all when no pick stands yet - no line, no history
        // entry (design 4.4)
        if (!currentResponse) return false;
        isEcho = true;
        marks.text = `[${t(currentResponse, ctx.state.vars)}]`;
    } else {
        collectTokens([entry], ctx, lineIndex, marks);
    }

    // the same line's source form, so the translation table can be read by
    // what the author wrote rather than by what the state substituted in (4.9)
    const hit = lookup(keyTokens([entry], ctx, lineIndex).trim());
    if (hit !== null) marks.text = substVars(hit, ctx.state.vars, ctx.state);

    // /time is the scene clock: its label recolours the wash hue; the
    // authored wash strength (atmosphereMood) is untouched, and an
    // explicit /atmosphere later still wins for its beat
    if (marks.divider === "time") applyTimeAtmosphere(marks.text);

    // a journal entry (design 4.26): the resolved text appends to the list
    // and the line draws nothing - no sheet, no history, no textbox pacing
    if (marks.journal) {
        const text = marks.text.trim();
        if (text) {
            // parsed and sanitized like any drawn line, so inline markup
            // reads in the panel exactly as it would on the page (4.26)
            journalEntries.push(DOMPurify.sanitize(marked.parse(text)));
            refreshJournalList();
            updateToolbarRelevance(); // the Journal button arrives with its first entry (4.32)
        }
        return false;
    }

    // an /edited riding a message tags it above; alone with no prose it
    // tags the nearest one, and prose beside it means the marker is
    // ignored (4.39)
    if (
        marks.edited &&
        !marks.text.trim() &&
        !marks.message &&
        !marks.unsent &&
        !marks.messageDeleted &&
        !marks.image
    ) {
        const bubble = eventBubble(ctx);
        if (
            bubble &&
            bubble.isConnected &&
            !bubble.classList.contains("unsent") &&
            !bubble.classList.contains("deleted")
        ) {
            bubble.querySelector(".msg-tag")?.remove();
            const tag = editedTag();
            const status = bubble.querySelector(".msg-status");
            if (status) status.before(tag);
            else bubble.appendChild(tag);
            rewriteEntry(bubble);
        }
        return false;
    }

    // a send resolves its own typing indicator in place, wherever it sits
    // in the chain: the line draws nothing of its own (4.39)
    if (marks.message) {
        const key = fold(marks.message);
        const typed = ctx.msgTyping.get(key);
        if (typed) {
            resolveIndicator(ctx, key, typed, marks.text);
            return false;
        }
    }

    const storyLine = document.createElement("div");
    storyLine.className = "story-line";
    // message typing model: own sent messages type out as a draft then
    // flip to sent; other people's sent messages sit behind a typing
    // indicator for the time the text takes to write, then land whole
    let typingMode = null;

    if (marks.colour !== null) {
        storyLine.style.color = marks.colour.replace("colour", "").replace("reset", config.textColour).trim();
    }
    if (marks.effects.length) storyLine.classList.add(...marks.effects);
    if (ctx.effectPart.length) storyLine.classList.add(...ctx.effectPart);

    // render as a message, a sheet line, or plain prose (4.39: a picture
    // or the part's pov alone draws a bubble too)
    const foundmessagepov =
        marks.unsent ||
        marks.message ||
        marks.messageDeleted ||
        (marks.image ? (marks.pov || ctx.partmessagepov) : null);
    const sheetKind = foundmessagepov ? null : marks.sheet;
    // any drawn line without the sheet marker ends the sheet: the same rule
    // that ends a message thread, and a marker-only line draws nothing so it
    // leaves the sheet open (design 4.23)
    if (sheetKind !== ctx.sheetKind) closeSheet(ctx);
    if (sheetKind) {
        // parse markdown to html; marked allows raw html through, so it
        // goes into innerHTML only after DOMPurify has stripped anything active
        storyLine.innerHTML = DOMPurify.sanitize(marked.parse(marks.text));
        if (!ctx.sheet) {
            ctx.sheet = document.createElement("div");
            ctx.sheet.className = sheetKind;
            ctx.sheet.appendChild(storyLine);
            // inserted with its first line, so the entrance flourish runs
            // once the sheet has anything to show
            ctx.storyPart.appendChild(ctx.sheet);
        } else {
            ctx.sheet.appendChild(storyLine);
        }
        ctx.sheetKind = sheetKind;
        // the sheet carries its own colour, so pov and message grouping both
        // start over behind it (the message rule, mirrored)
        ctx.messagescontainer = null;
        ctx.lastmessageobj = null;
        ctx.lastmessagepov = null;
        ctx.messagetitle = null;
        ctx.lastpovcontainer = null;
        ctx.lastpov = null;
    } else if (foundmessagepov) {
        if (!ctx.partmessagepov) ctx.partmessagepov = foundmessagepov;
        if (!marks.messageDeleted) {
            typingMode = marks.unsent
                ? "unsent"
                : caseCheck(foundmessagepov) === ctx.msgMine
                  ? "own"
                  : "other";
        }
        // the bubble's content: a picture rides above the caption, a
        // flashback tombstone wears its line, an /edited tags it (4.39)
        const caption = document.createElement("div");
        caption.className = "msg-text";
        caption.innerHTML = DOMPurify.sanitize(
            marked.parse(
                marks.messageDeleted && !marks.text.trim()
                    ? DELETED_LINE
                    : marks.text
            )
        );
        if (marks.image) {
            const pic = document.createElement("img");
            pic.className = "msg-img";
            pic.src = `images/${marks.image}`;
            pic.alt = "";
            storyLine.appendChild(pic);
        }
        storyLine.appendChild(caption);
        if (marks.edited) storyLine.appendChild(editedTag());
        [ctx.messagescontainer, ctx.lastmessageobj, ctx.lastmessagepov] = formatMessage(
            ctx.partpovcontainer || ctx.storyPart,
            ctx.messagescontainer,
            storyLine,
            ctx.lastmessageobj,
            foundmessagepov,
            ctx.lastmessagepov,
            ctx.partmessagepov,
            typingMode !== null,
            t(ctx.messagetitle || ctx.messageparttitle),
            ctx.state
        );
        if (marks.messageDeleted) {
            // the tombstone wears the neutral surface from the start
            storyLine.classList.add("deleted");
            storyLine.style.background = "";
            storyLine.style.color = "";
        }
        if (typingMode && caseCheck(foundmessagepov) !== ctx.msgMine) {
            // other side typing: the indicator lives on the author line
            // itself ("Nev is typing…"), bubble hidden until the send lands
            let authorEl = storyLine.previousElementSibling;
            if (!authorEl || !authorEl.classList.contains("message-author")) {
                const authors = storyLine.parentElement?.querySelectorAll(".message-author");
                authorEl = authors?.length ? authors[authors.length - 1] : null;
            }
            if (authorEl) {
                authorEl.classList.add("typing-author");
                authorEl.textContent = `${foundmessagepov} is typing…`;
            }
        }
        // the thread this variant's events walk (4.39): a drawn message
        // re-centres events on itself, an indicator joins the name map
        ctx.msgChain.push(storyLine);
        ctx.msgTarget = null;
        ctx.msgNearestBlind = false; // the draw re-establishes the nearest
        if (typingMode) {
            ctx.msgTyping.set(fold(foundmessagepov), storyLine);
        }
        if (
            !marks.unsent &&
            !marks.messageDeleted &&
            caseCheck(foundmessagepov) === ctx.msgMine
        ) {
            moveStatusTag(ctx, storyLine);
        }
        if (!atBottom) showNewMessages();
        ctx.lastpovcontainer = null;
        ctx.lastpov = null;
    } else {
        // parse markdown to html; marked allows raw html through, so it
        // goes into innerHTML only after DOMPurify has stripped anything active
        storyLine.innerHTML = DOMPurify.sanitize(marked.parse(marks.text));
        // a /day or /time label draws centered in the flow, outside the
        // thread, and ends the merge run like prose (4.39)
        if (marks.divider) storyLine.classList.add("divider", marks.divider);
        ctx.messagescontainer = null;
        ctx.lastmessageobj = null;
        ctx.lastmessagepov = null;
        ctx.messagetitle = null;
        ctx.lastpovcontainer = addNewLine(
            ctx.partpovcontainer || ctx.storyPart,
            storyLine,
            marks.pov || ctx.partpov,
            ctx.lastpov,
            ctx.lastpovcontainer,
            ctx.partpov,
            ctx.state
        );
        ctx.lastpov = marks.pov || ctx.partpov;
    }

    // wide-screen margin notes/asides: freeze the sheet wrapper's top
    // now (the preceding paragraph has finished typing, so its height
    // is final) instead of letting its static position drift as later
    // content above it settles
    if (
        (sheetKind === "aside" || sheetKind === "note") &&
        ctx.sheet &&
        !document.body.classList.contains("presentation-textbox") &&
        window.matchMedia("(min-width: 1250px)").matches
    ) {
        // offsetTop is already relative to the sheet's own containing
        // block (the pov container), so freezing it is exact where a
        // rect-difference against the story container was not
        ctx.sheet.style.top = `${ctx.sheet.offsetTop}px`;
    }

    // the bubble's furniture is in place, so the history row takes the
    // html the reader sees (4.39)
    const lineHtml = storyLine.innerHTML;
    // ensure we wait the right amount of time between lines of text
    const speed = parsePaceMultiplier(marks.pace) * ctx.partPace * config.textSpeed;
    if (typingMode === "other") {
        // the other side writes first: their indicator stands for the
        // time the text takes to type (capped), then the bubble lands
        // whole instead of typewriter-revealing a finished thought
        const typeMs = Math.min(2500, Math.max(250, marks.text.length * speed));
        await wait(typeMs);
        resolveIndicator(ctx, fold(foundmessagepov), storyLine, "");
        storyLine.dataset.speed = 0;
    } else {
        storyLine.dataset.speed = speed;
    }
    await revealLine(storyLine);
    if (typingMode === "own") {
        // typed out as a draft, now it sends
        resolveIndicator(ctx, fold(foundmessagepov), storyLine, "");
    }

    // recorded once the line is on screen: the step it belongs to is the
    // snapshot a jump restores (4.4), and the entry carries the line's own
    // state for rollback - so entry i's snapshot is the state line i had
    // (4.4 P12); a rollback parks here with the line drawn
    const record = await recordLine(
        lineHtml,
        foundmessagepov || marks.pov || ctx.partpov,
        ctx,
        isEcho
    );
    if (foundmessagepov && record) {
        // a message line stashes the row its events rewrite (4.39)
        record.msg = marks.unsent ? "unsent" : "sent";
        storyLine._hist = record;
    }
    return true;
}

// landingIn: whether this line list reaches the anchor without mutating
// anything - only the taken branch of an /if counts (design 1.6)
function landingIn(lines, ctx) {
    for (const entry of lines || []) {
        if (entry.length === 1 && entry[0].t === "if") {
            const branch = evalCond(entry[0].cond, ctx.state) ? entry[0].then : entry[0].else;
            if (landingIn(branch, ctx)) return true;
            continue;
        }
        if (entry.length === 1 && entry[0].t === "mk" && entry[0].k === "anchor" && entry[0].v === ctx.landing) {
            return true;
        }
    }
    return false;
}

async function renderLineList(entries, ctx) {
    for (let lineIndex = 0; lineIndex < entries.length; lineIndex++) {
        if (ctx.generation !== renderGeneration) return; // the view was wiped
        const entry = entries[lineIndex];
        if (entry.length === 1 && entry[0].t === "if") {
            // block form: only the taken branch is ever visible
            const branch = evalCond(entry[0].cond, ctx.state) ? entry[0].then : entry[0].else;
            // display starts at the anchor: anything before it never draws
            if (ctx.landing && !landingIn(branch, ctx)) continue;
            await renderLineList(branch, ctx);
            if (ctx.stopped) return;
            continue;
        }
        if (ctx.landing) {
            if (entry.length === 1 && entry[0].t === "mk" && entry[0].k === "anchor" && entry[0].v === ctx.landing) {
                ctx.landing = null; // this marker is where display begins
                continue;
            }
            continue; // before the anchor: skip it entirely
        }
        if (entry.length === 1 && entry[0].t === "choices") {
            if ((await renderInlineChoices(entry[0], ctx)) === "stop") {
                ctx.stopped = true;
                return;
            }
            continue;
        }
        // textbox pacing (4.21): every line after the first waits for a
        // click; branches and thread bodies park the same way
        if (linePacing && ctx.drewLine) {
            await parkForLine(ctx);
            if (ctx.generation !== renderGeneration) return;
        }
        if (await renderLineTokens(entry, ctx, lineIndex)) ctx.drewLine = true;
    }
}

async function renderText(nodeContainer, state, node, variant, nodeId, storyIndex, isCurrent) {
    const storyPart = document.createElement("div");
    storyPart.className = "story-part";

    nodeContainer.appendChild(storyPart);

    textRevealing = true;

    // the node colour choice
    if (variant.colour) storyPart.style.color = variant.colour;

    // the speed for this part
    const partPace = parsePaceMultiplier(variant.pace);

    // any effect classes
    const effectPart = variant.effect ? variant.effect.split() : [];

    const partpov = variant.pov;
    let partpovcontainer;
    if (partpov) {
        partpovcontainer = createPOVContainer(partpov, state);
        storyPart.appendChild(partpovcontainer)
    }

    updateBackground(variant.background);
    updateImage(variant.image);
    updateWeather(variant.weather);
    updateMusic(variant.music);
    // the node's scene look (design 4.14): the dials carry across nodes, so
    // a key applies on entry and an absent one keeps the path's current look
    applySceneKeys(variant, state);

    // the context every line shares; branch state (pov chains, message
    // containers, the node's title) carries across lines like the old loop
    const ctx = {
        state,
        node,
        nodeId,
        storyPart,
        partPace,
        effectPart,
        partpov,
        partpovcontainer,
        // pre-increment visit number: branch 0 on the first visit, matching
        // the walk assignVisiblePovs did while entering the node
        visitNumber: Math.max(0, (state.visits[nodeId] || 1) - 1),
        partmessagepov: variant.messagepov || partpov,
        messageparttitle: variant.messagetitle,
        messagetitle: null,
        messagescontainer: null,
        lastmessageobj: null,
        lastmessagepov: null,
        lastpov: null,
        lastpovcontainer: null,
        // the messaging thread this variant walks (design 4.39): the drawn
        // bubbles in order, the outstanding typing indicators by case-folded
        // name, each /anchor's bubble and the /target park over them
        msgChain: [],
        msgTyping: new Map(),
        msgAnchors: new Map(),
        msgTarget: null, // element | null | "unknown" after a /recap
        msgNearestBlind: false, // a /recap: the nearest is unknown (4.39)
        msgStatus: null, // the Delivered/Read tag on your newest message
        msgMine: caseCheck(variant.messagepov || partpov),
        // paper sheets (design 4.23): the open element and the kind that fills it
        sheet: null,
        sheetKind: null,
        // inline picks (design 1.3) and anchor landing (1.6) read these
        stepIndex: storyIndex,
        isCurrent,
        landing: (state.anchors && state.anchors[storyIndex]) || null,
        stopped: false,
        drewLine: false, // textbox pacing: the first drawn line never parks (4.21)
        generation: renderGeneration,
    };
    nodeContainer._renderCtx = ctx;

    await renderLineList(variant.lines || [], ctx);
    if (ctx.landing) {
        // the anchor's branch never rendered (a false condition hid it):
        // fall back to drawing the node from the top (design 1.6)
        ctx.landing = null;
        await renderLineList(variant.lines || [], ctx);
    }
    textRevealing = false;
    // skip-read: a live node that finished drawing counts as read, one that
    // stopped mid-passage counts as unread (design 4.4)
    if (liveRender && ctx.generation === renderGeneration) markRead(nodeId, !ctx.stopped);
    return ctx.stopped;
}

// ---- inline choices (design 1.3) ------------------------------------------

// the live /choices block the walk is parked on, if any; cleared by its own
// pick, by clearView, or right after the wait - skip never forces a pick
let pendingInlinePick = null;

// run an inline pick through the transition function and publish it: a
// continue deepens the live step in place (one object, so ctx.state keeps
// seeing the effects just applied), an exit grows the path and hands the
// running render loop its new step to draw
function applyInlineRender(action) {
    liveRender = true; // a pick is a live transition even right after a load (4.3)
    pendingUnlocks = []; // stale queue entries never leak into a grant (4.3)
    const pathBefore = (currentState || emptyState()).path.length;
    const result = applyTransition(currentState || emptyState(), action);
    if (!result.steps.length) return null;
    grantUnlocks(); // live transitions only; replay is silenced (design 4.3)
    recordEnding(result.state);
    stopSkipAtUnread(pathBefore, result.state);
    if (result.steps.length === 1) {
        // continue flavor: same step index, same object identity (design 2.2)
        const step = result.steps[0];
        if (step.index < stepStates.length) {
            Object.assign(stepStates[step.index], step.state);
            currentState = stepStates[step.index];
        } else {
            currentState = result.state;
        }
    } else {
        // exit flavor: the record replaces the live step's snapshot and the
        // entry it led to follows; no renderForward call here - the loop
        // already inside renderNode stops and walks on to the new step
        const from = result.steps[0].index;
        stepStates = stepStates.slice(0, from);
        for (const step of result.steps) stepStates.push(step.state);
        currentState = result.state;
    }
    saveStateToURL(result.state);
    renderHud(); // the HUD repaints as the state lands (4.32)
    updateToolbarRelevance(); // the inline flow draws no renderForward pass
    return result;
}

// choice consequence hints (config.choiceHints): qualitative previews
// derived from the mood/relationship effects on the choice, so a player
// can feel why a later beat forked without seeing numbers. Flags,
// unlocks and raw vars produce no hint: their surprises stay surprises.
const MOOD_HINT_WORDS = {
    happy: "happier", sad: "sadder", angry: "angrier", anxious: "more anxious",
    calm: "calmer", content: "more content", excited: "more excited",
    confused: "more confused", frustrated: "more frustrated", lonely: "lonelier",
    determined: "more determined", powerless: "more powerless",
    confident: "more confident", surprised: "more surprised",
    disgusted: "more disgusted", trusting: "more trusting",
    submitting: "more submissive", resisting: "more resistant", horny: "hornier",
};
function hintCap(name) {
    return name ? name.charAt(0).toUpperCase() + name.slice(1) : name;
}
function moodAxisHint(char, axis, val) {
    const who = hintCap(char);
    const words = {
        valence: ["feels better", "feels worse"],
        arousal: ["feels more keyed up", "settles down"],
        agency: ["feels more in control", "feels less in control"],
        certainty: ["feels more certain", "feels less certain"],
        connection: ["feels more connected", "feels more alone"],
    }[axis];
    return words ? `${who} ${val < 0 ? words[1] : words[0]}` : null;
}
function relAxisHint(a, b, axis, val) {
    const A = hintCap(a);
    const B = hintCap(b);
    const up = val >= 0;
    switch (axis) {
        case "closeness":
            return up ? `${A} feels closer to ${B}` : `${A} feels more distant from ${B}`;
        case "clarity":
            return up ? `${A} has fewer unsaid things with ${B}` : `${A} has more unsaid things with ${B}`;
        case "stability":
            return up ? `${A}'s trust in ${B} steadies` : `${A}'s trust in ${B} wobbles`;
        case "affect":
            return up ? `${A} feels warmer toward ${B}` : `${A} feels cooler toward ${B}`;
        case "power":
            return up ? `${B} holds more power` : `${A} holds more power`;
        default:
            return null;
    }
}
function choiceHintText(choice) {
    if (!config.choiceHints || !choice.effects) return "";
    const hints = [];
    const seenMood = new Set();
    const seenRel = new Set();
    for (const fx of choice.effects) {
        if (hints.length >= 3) break;
        let hint = null;
        if (fx.op === "mood_delta") {
            if (seenMood.has(fx.char)) continue;
            seenMood.add(fx.char);
            const word = MOOD_HINT_WORDS[fx.emotion] || `more ${fx.emotion}`;
            hint = `${hintCap(fx.char)} feels ${word}`;
        } else if (fx.op === "mood_axis_add") {
            if (seenMood.has(fx.char)) continue;
            seenMood.add(fx.char);
            hint = moodAxisHint(fx.char, fx.axis, fx.val);
        } else if (fx.op === "rel_axis_add") {
            const pair = `${fx.a}.${fx.b}`;
            if (seenRel.has(pair)) continue;
            seenRel.add(pair);
            hint = relAxisHint(fx.a, fx.b, fx.axis, fx.val);
        } else if (fx.op === "rel_delta") {
            const pair = `${fx.a}.${fx.b}`;
            if (seenRel.has(pair)) continue;
            seenRel.add(pair);
            const words = {
                close_friends: "closer friends", lovers: "in love",
                complicated: "complicated", owned: "owned",
                dominant: "dominant", submissive: "submissive",
                dating: "dating", partners: "partners", engaged: "engaged",
                married: "married", pet: "pet", exes: "exes",
                estranged: "estranged", situationship: "in a situationship",
                open: "open", owner: "owner", keeper: "keeper",
            };
            const word = words[fx.status] || fx.status.replace(/_/g, " ");
            hint = `${hintCap(fx.a)} feels more ${word} toward ${hintCap(fx.b)}`;
        }
        if (hint && !hints.includes(hint)) hints.push(hint);
    }
    return hints.join("; ");
}
function appendChoiceHint(button, choice) {
    const hint = choiceHintText(choice);
    if (!hint) return;
    const span = document.createElement("span");
    span.className = "choice-hint";
    span.textContent = hint;
    button.appendChild(span);
}

// the buttons of one inline block, in the flow where the block sits; live
// buttons go active and clickable, record buttons freeze as a receipt, and
// locked ones (design 4.4) stay disabled among them in source order
async function renderInlineButtons(block, visible, ctx, mode, onPick, locked = []) {
    const container = document.createElement("div");
    container.className = "story-choices";
    // inside the pov container when there is one: the node's prose and
    // messages accumulate there, so appending to storyPart instead left
    // every following line rendering *above* the choices in the flow
    (ctx.partpovcontainer || ctx.storyPart).appendChild(container);

    const buttons = [];
    const display = [...new Set([...visible, ...locked])].sort((a, b) => a - b);
    for (const c of display) {
        const choice = block.choices[c];
        const button = document.createElement("button");
        button.type = "button";
        if (locked.includes(c)) {
            // informational only: disabled for good, reason under the label
            button.className = "story-choice locked";
            button.innerHTML = choiceHtml(choice.label, choice.lock, ctx.state.vars);
            button.title = t(choice.lock, ctx.state.vars);
            button.disabled = true;
            container.appendChild(button);
            keepView();
            continue;
        }
        button.className = "story-choice";
        button.innerHTML = choiceHtml(choice.label, null, ctx.state.vars);
        appendChoiceHint(button, choice);
        button.disabled = true; // not clickable until every choice is on screen
        if (mode.selected !== null && mode.selected !== undefined) {
            button.classList.add(c === mode.selected ? "selected" : "unselected");
        } else if (mode.live) {
            button.classList.add("active");
        } else {
            button.classList.add("unselected"); // a past step with no pick here
        }
        container.appendChild(button);
        buttons.push({ button, c });
        keepView();
    }

    if (mode.live) {
        for (const { button, c } of buttons) {
            button._clickButton = () => {
                if (!ctx.isCurrent || ctx.stopped) return;
                // the click is a pick: freeze the block as a receipt first
                for (const other of buttons) {
                    other.button.removeEventListener("click", other.button._clickButton);
                    other.button.disabled = true;
                    other.button.classList.remove("active");
                    other.button.classList.remove("browsing"); // taken, so unringed (4.28)
                    other.button.classList.add(other.c === c ? "selected" : "unselected");
                }
                onPick(c);
            };
            button.disabled = false;
            button.addEventListener("click", button._clickButton);
        }
    }
    return buttons;
}

// one /choices block at its position in the walk: a pick this step already
// made draws as a record, the live block parks the walk until the reader
// chooses; resolves "stop" for exit flavors, "continue" to keep revealing
async function renderInlineChoices(block, ctx) {
    const state = ctx.state;
    const stepIndex = ctx.stepIndex;
    const nodeId = state.path[stepIndex];
    const node = storyData.nodes[nodeId];
    const variantIndex = node ? variantIndexFor(state, node, stepIndex) : 0;
    const records = state.inline && Array.isArray(state.inline[stepIndex]) ? state.inline[stepIndex] : null;
    const record = records ? records.find(r => r.b === block.b) : null;

    const visible = [];
    const lockedVisible = [];
    for (let c = 0; c < block.choices.length; c++) {
        const choice = block.choices[c];
        if (
            node &&
            inlineChoiceVisible(state, nodeId, variantIndex, stepIndex, block.b, c, choice)
        ) {
            visible.push(c);
        } else if (
            node &&
            inlineLockReason(state, nodeId, variantIndex, stepIndex, block.b, c, choice)
        ) {
            lockedVisible.push(c);
        }
    }

    if (record) {
        // this step already picked here: force the recorded choice in even if
        // its gate closed since (the pick really happened, design 2.2)
        const choice = block.choices[record.c];
        if (choice && !visible.includes(record.c)) visible.push(record.c);
        visible.sort((a, b) => a - b);
        // the recorded pick is the standing response from here on (4.4),
        // and it can no longer be one of the locked buttons
        if (choice) currentResponse = choice.label;
        const locked = lockedVisible.filter(c => c !== record.c);
        await renderInlineButtons(block, visible, ctx, { live: false, selected: record.c }, null, locked);
        if (choice && choice.then) {
            // the recorded thread draws in place, then the gather resumes (1.3)
            await renderLineList(choice.then, ctx);
            if (ctx.stopped) return "stop";
        }
        return choice && (choice.to || choice.return) ? "stop" : undefined;
    }

    if (!ctx.isCurrent) {
        // a past step whose block never fired: buttons exist as a record only
        if (visible.length || lockedVisible.length) {
            await renderInlineButtons(block, visible, ctx, { live: false, selected: null }, null, lockedVisible);
        }
        return undefined;
    }

    if (!visible.length) {
        // all locked: the block shows its reasons, then passes through like
        // an empty set (design 4.4)
        if (lockedVisible.length) {
            await renderInlineButtons(block, [], ctx, { live: false, selected: null }, null, lockedVisible);
        }
        return undefined; // empty set passes through (1.3)
    }

    // a view reset happened underneath this walk: do not park on a dead page
    if (renderGeneration !== ctx.generation) return "stop";

    const fallbackOnly = visible.every(c => block.choices[c].fallback);

    // settle/pick/ticket are built before the fade so a click the moment the
    // buttons enable already has somewhere to go
    let settle;
    const done = new Promise(resolve => {
        settle = resolve;
    });
    let picked = false;
    const pick = c => {
        if (picked) return;
        picked = true;
        const result = applyInlineRender({ type: "inline", b: block.b, c });
        if (!result) {
            picked = false; // the gate closed under us: keep waiting
            return;
        }
        // the pick is now the standing response (design 4.4)
        currentResponse = block.choices[c].label;
        if (result.steps.length > 1) {
            settle("stop"); // an exit (or early return): the target draws next
            return;
        }
        const choice = block.choices[c];
        if (choice && choice.then) {
            // the thread draws before the gather resumes (design 1.3); a
            // nested block inside it can park or stop the walk
            textRevealing = true;
            renderLineList(choice.then, ctx).then(() => {
                settle(ctx.stopped ? "stop" : "continue");
            });
            return;
        }
        settle("continue");
    };
    const ticket = {
        fallbackOnly,
        takeFallback: () => pick(visible[0]),
        cancel: outcome => settle(outcome),
    };

    if (!fallbackOnly) {
        await renderInlineButtons(block, visible, ctx, { live: true, selected: null }, pick, lockedVisible);
    }
    // fallback-only shows no buttons: autoAdvance takes the first (design 1.3)

    pendingInlinePick = ticket;
    textRevealing = false; // clicks during the wait must reach the buttons
    disarmRollbackGate(); // a live block spends the rollback gate (4.4 P12)
    if (fallbackOnly) {
        cancelAutoAdvance();
        autoAdvanceTimer = setTimeout(() => {
            autoAdvanceTimer = null;
            if (pendingInlinePick === ticket) ticket.takeFallback();
        }, structuralDelay());
    }

    const outcome = await done;
    if (pendingInlinePick === ticket) pendingInlinePick = null;
    textRevealing = true;
    return outcome;
}

// the choices on screen right now: gated by conditions and by revisit
function activeChoiceButtons() {
    return [...storyContainer.querySelectorAll(".story-choice.active:not(:disabled)")];
}

// choice key hints (4.35): the digit badges re-derive from the same live
// list the 1-9 handler reads, so a badge can never disagree with its key;
// Alt toggles body.hints-on and every refresh restamps from scratch
function refreshKeyHints() {
    document.querySelectorAll(".story-choice .key-hint").forEach(badge => badge.remove());
    if (!document.body.classList.contains("hints-on")) return;
    activeChoiceButtons()
        .slice(0, 9) // a tenth choice gets no badge and no key (4.28)
        .forEach((button, i) => {
            const badge = document.createElement("span");
            badge.className = "key-hint";
            badge.setAttribute("aria-hidden", "true"); // the label reads alone
            badge.textContent = String(i + 1);
            button.prepend(badge);
        });
}

// the shortcut overlay's table (4.35): data, not markup - a future
// binding adds one line here and cannot drift from the handler
const KEYS = [
    ["Space / Enter", "advance or take the ringed choice"],
    ["1-9", "pick that choice"],
    ["Arrow keys", "walk the choices"],
    ["Esc", "close"],
    ["Ctrl/Cmd+S", "quicksave"],
    ["Ctrl/Cmd+Z", "rollback one line"],
    ["Alt", "show choice key hints"],
    ["?", "open this overlay"],
];

let keysReturnFocus = null;

function openKeysModal() {
    const modal = document.getElementById("keys-modal");
    if (!modal.hidden) return;
    keysReturnFocus = document.activeElement;
    const table = document.getElementById("keys-table");
    table.replaceChildren(
        ...KEYS.map(([keys, what]) => {
            const row = document.createElement("tr");
            const key = document.createElement("th");
            key.scope = "row";
            key.textContent = keys;
            const desc = document.createElement("td");
            desc.textContent = what;
            row.append(key, desc);
            return row;
        })
    );
    modal.hidden = false;
    document.getElementById("keys-close").focus();
}

function closeKeysModal() {
    const modal = document.getElementById("keys-modal");
    if (modal.hidden) return;
    modal.hidden = true;
    if (keysReturnFocus && keysReturnFocus.isConnected) keysReturnFocus.focus();
    keysReturnFocus = null;
}

// click / Space / Enter: finish the text reveal if it is still going, else
// follow the one choice when the story is linear at this point, else follow
// an unconditional `next`
function advanceOrReveal() {
    if (chapterCardHolding) return; // the card owns input for its beat (4.27)
    cancelAutoAdvance();
    if (pendingInput) {
        // design 4.6: an unprompted input holds the story until it is
        // answered, so put the reader back in the field
        pendingInput.field.focus();
        return;
    }
    if (rollbackGate && parkWaiters.length) {
        // parked by a rollback: each press draws exactly one more line (4.4)
        stepForwardFromPark();
        return;
    }
    // textbox pacing (4.21): a parked line advances one line; a line still
    // typing finishes that line alone - one press never skips the node
    if (lineParkWaiters.length) {
        wakeLineParks();
        return;
    }
    if (textRevealing) {
        // one press finishes the current line only: skip is the Skip
        // button's job, never a side effect of reading ahead (a click
        // during typing used to engage skip-read through every
        // already-read node, dumping the story at full speed)
        lineDone = true;
        for (const entry of [...pendingWaits]) entry.finish();
        return;
    }
    if (pendingInlinePick) {
        // parked on a mid-node block: a lone button follows itself, a
        // fallback-only block takes its first fallback, never the story's
        // end-of-node advance (design 1.3)
        if (pendingInlinePick.fallbackOnly) {
            pendingInlinePick.takeFallback();
            return;
        }
        const inline = activeChoiceButtons();
        if (inline.length === 1) inline[0].click();
        return;
    }
    const choices = activeChoiceButtons();
    if (choices.length === 1) {
        choices[0].click();
        return;
    }
    if (!choices.length) applyAndRender({ type: "advance" });
}

function unselectChoices() {
    const choiceButtons = document.getElementsByClassName("story-choice");
    for (const button of choiceButtons) {
        // the restart button stays live and locked buttons keep their reason
        // (design 4.4), everything else becomes a record
        if (button.classList.contains("redo") || button.classList.contains("locked")) continue;
        button.removeEventListener("click", button._clickButton);
        button.disabled = true;
        button.classList.remove("active");
        button.classList.remove("browsing"); // a taken choice stops ringing (4.28)
        button.classList.add("unselected");
        if (button.classList.contains("selected")) {
            button.classList.remove("unselected");
        }
    }
    refreshKeyHints(); // the pick froze the block: no live keys left (4.35)
}

function redoButton() {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "story-choice redo";
    button.textContent = "Restart story";
    button.style.backgroundColor = config.accentColour || "#c4b5fd";
    button.style.opacity = 1;

    // handle the reset action
    button.addEventListener("click", resetStory);
    return button;
}

async function renderChoices(nodeContainer, state, storyIndex, node, variant, isCurrent, ctx) {
    const choicesContainer = document.createElement("div");
    choicesContainer.className = "story-choices";
    nodeContainer.appendChild(choicesContainer);

    // the choices this step's state allows
    const choices = visibleChoices(state, node, variant, state.path, storyIndex);
    // locked-visible ones render beside them, disabled with their reason
    // (design 4.4); informational only, never exits and never live
    const locked = lockedChoices(state, node, variant, state.path, storyIndex);

    // previously picked (4.36): every pick that entered a step, keyed the
    // way usedKey keys it - the leaving node, its variant and the choice's
    // index in that variant - so a choice taken anywhere in the run shows
    // its mark when offered again; presentation only, nothing consumed
    const pickedKeys = new Set();
    for (let i = 1; i < (state.path || []).length; i++) {
        const pick = Array.isArray(state.picks) ? state.picks[i] : null;
        if (Number.isInteger(pick) && pick >= 0) {
            pickedKeys.add(usedKey(state.path[i - 1], state.variants[i - 1], pick));
        }
    }
    const variantIndex = variantIndexFor(state, node, storyIndex);

    // when only fallbacks remain the node offers no buttons; advance takes
    // the first one (design 1.3)
    const fallbackOnly = choices.length > 0 && choices.every(choice => choice.fallback);
    const shown = fallbackOnly ? [] : choices;

    // an ending, or a node with no live exit, offers a restart instead; a
    // node about to follow `next` shows nothing and continues on advance;
    // an ending inside a tunnel shows nothing and pops on advance (design 1.9)
    const tunneled = Boolean(node.end && state.call && state.call.length);
    const isEnd =
        !tunneled && (node.end || (choices.length === 0 && !liveNext(state, node)));

    const buttons = [];

    // clickable and locked buttons interleave in source order; an ending
    // node still offers no clickable choices of its own
    if (!tunneled) {
        const drawn = isEnd ? [] : shown;
        const drawnSet = new Set(drawn);
        const lockedSet = new Set(locked);
        // a heading draws only while its section shows a choice (4.19):
        // everything read or gated away hides the header with it
        const headedContent = new Set();
        let section = null;
        for (const choice of variant.choices || []) {
            if (choice.heading) section = choice;
            else if (section && (drawnSet.has(choice) || lockedSet.has(choice))) {
                headedContent.add(section);
            }
        }
        for (const choice of variant.choices || []) {
            if (choice.heading) {
                if (!headedContent.has(choice)) continue;
                const heading = document.createElement("div");
                heading.className = "choice-heading";
                heading.innerHTML = choiceHtml(choice.heading, null, state.vars);
                buttons.push(heading);
                continue;
            }
            const isLocked = lockedSet.has(choice);
            if (!isLocked && !drawnSet.has(choice)) continue;
            const choiceButton = document.createElement("button");
            choiceButton.type = "button";
            if (isLocked) {
                choiceButton.className = "story-choice locked";
                choiceButton.innerHTML = choiceHtml(choice.label, choice.lock, state.vars);
                choiceButton.title = t(choice.lock, state.vars);
                choiceButton.disabled = true; // stays disabled: never an exit
                buttons.push(choiceButton);
                continue;
            }
            const i = drawn.indexOf(choice);
            choiceButton.className = "story-choice";
            choiceButton.innerHTML = choiceHtml(choice.label, null, state.vars);
            appendChoiceHint(choiceButton, choice);
            // a choice this run took before wears the mark when the node
            // offers it again (4.36); the glyph stays out of the label text
            const rawIndex = (variant.choices || []).indexOf(choice);
            // the node's id rides the step's path entry, not the node object
            if (isCurrent && pickedKeys.has(usedKey(state.path[storyIndex], variantIndex, rawIndex))) {
                choiceButton.classList.add("picked");
                const badge = document.createElement("span");
                badge.className = "picked-badge";
                badge.textContent = "✓";
                badge.setAttribute("aria-hidden", "true");
                choiceButton.appendChild(badge);
            }
            // not clickable until every choice has finished fading in
            choiceButton.disabled = true;

            // unselected past choices get the class applied
            if (!isCurrent) {
                // if the next part of the story is this past choices target, it was chosen
                if (currentState.path[storyIndex + 1] === choice.to) {
                    choiceButton.classList.add("selected");
                } else {
                    choiceButton.classList.add("unselected");
                }
            } else {
                choiceButton.classList.add("active");
            }

            // handle the choice selection
            choiceButton._clickButton = () => {
                if (isCurrent) {
                    choiceButton.classList.add("selected");
                    unselectChoices();
                    applyAndRender({ type: "choice", index: i });
                }
            }

            choiceButton.addEventListener("click", choiceButton._clickButton);
            buttons.push(choiceButton);
        }
    }

    // a recorded frontmatter pick's thread draws after the list,
    // mirroring inline threads (frontmatter `then:`)
    const recordedPick = Number.isInteger(state.picks?.[storyIndex + 1])
        ? variant.choices?.[state.picks[storyIndex + 1]]
        : null;
    if (ctx && recordedPick?.then) {
        await renderLineList(recordedPick.then, ctx);
    }

    // if this is an ending node, show a redo button
    if (isEnd) {
        buttons.push(redoButton());
    }

    // group fade (4.25): every button appends in one pass and the CSS
    // opacity transition draws them in together
    for (const button of buttons) {
        choicesContainer.appendChild(button);
        keepView();
    }

    // enable the active choices once they are all on screen; disabled buttons
    // are skipped by the keyboard, so past choices stay out of the tab order;
    // locked buttons never enable (design 4.4); heading divs are not buttons
    if (isCurrent) {
        for (const button of buttons) {
            if (button.tagName === "BUTTON" && !button.classList.contains("locked")) {
                button.disabled = false;
            }
        }
        refreshKeyHints(); // the enable window changed the live set (4.35)

        const delay = autoDelay();
        // a clock arms only when its button is actually on screen (4.5)
        const clock =
            !fallbackOnly && !isEnd && !tunneled
                ? shown.find(choice => Number(choice.timeout) > 0)
                : null;
        if (fallbackOnly) {
            // nothing to click: the first fallback picks itself (design 1.3)
            cancelAutoAdvance();
            autoAdvanceTimer = setTimeout(() => {
                autoAdvanceTimer = null;
                applyAndRender({ type: "advance" });
            }, structuralDelay());
        } else if (clock && settings.timedChoices) {
            // the clock owns the progression while it runs: no auto-follow
            // races it, and the kill-switch means no clock at all
            cancelAutoAdvance();
            armCountdown(clock, shown.indexOf(clock), choicesContainer);
        } else if (tunneled && delay > 0) {
            // no buttons at all: auto-advance performs the pop (design 1.9)
            cancelAutoAdvance();
            autoAdvanceTimer = setTimeout(() => {
                autoAdvanceTimer = null;
                applyAndRender({ type: "advance" });
            }, delay);
        } else {
            // a linear node can follow its only choice on its own, so a story
            // reads hands-off; any reader input cancels it first
            const live = activeChoiceButtons();
            if (delay > 0 && live.length === 1) {
                cancelAutoAdvance();
                autoAdvanceTimer = setTimeout(() => {
                    autoAdvanceTimer = null;
                    const now = activeChoiceButtons();
                    if (now.length === 1) now[0].click();
                }, delay);
            } else if (settings.autoRead && delay !== null && liveNext(state, node)) {
                // auto reading moves a plain next page along too (4.5)
                cancelAutoAdvance();
                autoAdvanceTimer = setTimeout(() => {
                    autoAdvanceTimer = null;
                    applyAndRender({ type: "advance" });
                }, delay);
            }
        }
    }
}

async function renderNode(state, storyIndex, node) {
    const variant = nodeVariant(node, state.variants[storyIndex]);

    // create the node container
    const nodeContainer = document.createElement("div");
    nodeContainer.className = "story-node";
    nodeContainer.dataset.step = storyIndex;
    const isCurrent = storyIndex >= stepStates.length - 1;
    if (isCurrent) {
        // the live page picks the mode (4.21); one page at a time: only the
        // live container keeps .live, and the textbox CSS hides the rest
        // without anything leaving the DOM
        setPresentation(nodePresentation(node));
        for (const other of storyContainer.querySelectorAll(".story-node.live")) {
            other.classList.remove("live");
        }
        nodeContainer.classList.add("live");
        // a resume step is choice-only (1.9): its caller's text wears .live
        // beside it, so a tunnel return shows the scene it resumes
        if (state.resume && state.resume[storyIndex]) {
            const nodeId = state.path[storyIndex];
            for (let j = storyIndex - 1; j >= 0; j--) {
                if (state.path[j] !== nodeId) continue;
                const prior = storyContainer.querySelector(`.story-node[data-step="${j}"]`);
                if (prior) prior.classList.add("live");
                break;
            }
        }
    }
    // design 4.8: a fresh node enters in the style its front matter names
    // (4.29), unless the reader asked for reduced motion or the draw is a
    // skip - both draw instantly, class and all; `none` shares that path
    if (!motionReduced() && !skipMode && Number(config.nodeTransitionTime) > 0) {
        const style = node.transition || "rise";
        if (style !== "none") {
            nodeContainer.classList.add("node-enter");
            if (style !== "rise") nodeContainer.classList.add(`enter-${style}`);
        }
    }
    storyContainer.appendChild(nodeContainer);

    // a resume step shows the caller's choices only: no text, no effects, no
    // variant re-pick (design 1.9); the tunnel transcript stays above it
    if (state.resume && state.resume[storyIndex]) {
        await renderChoices(nodeContainer, state, storyIndex, node, variant, isCurrent, null);
        keepView();
        return;
    }

    // create the text; a mid-node exit pick stops it short: neither the
    // rest of the lines nor the end-of-node choices ever draw (design 1.3)
    const stopped = await renderText(nodeContainer, state, node, variant, state.path[storyIndex], storyIndex, isCurrent);

    // create the choices, if they exist
    if (!stopped) await renderChoices(nodeContainer, state, storyIndex, node, variant, isCurrent, nodeContainer._renderCtx);

    // ensure we have scrolled enough
    keepView();
}

// draw every step from fromIndex on, each from its own snapshot; paced
// marks a forward draw that may pace its lines (design 4.21), announce
// marks a walk that may open a chapter card (4.27 - the language redraw
// passes false: it repaints a chapter, it does not enter one)
async function renderForward(fromIndex, paced = false, announce = true) {
    const generation = renderGeneration;
    updateBackButton();
    updateRollbackButton();
    // exactly one fresh step in the textbox paces; every replay (and a
    // multi-step fall-through chain) draws instantly
    const steps = stepStates.length - fromIndex;
    linePacing =
        paced &&
        steps === 1 &&
        !skipMode &&
        nodePresentation(storyData.nodes[stepStates[fromIndex].path[fromIndex]]) === "textbox";
    for (let i = fromIndex; i < stepStates.length; i++) {
        // the view was cleared underneath us, stop appending
        if (generation !== renderGeneration) return;
        // an inline exit grew this draw into a multi-step one: the new step
        // joins the instant crowd, pacing only ever owns its first step (4.21)
        if (i > fromIndex) linePacing = false;

        const state = stepStates[i];
        const node = storyData.nodes[state.path[i]];

        // the echo's response: a full pass starts from nothing and each
        // step's entry pick overwrites it, an advance or pop inherits it
        // (design 4.4); partial passes carry the standing response over
        if (i === 0) currentResponse = null;
        const entryPick = Array.isArray(state.picks) ? state.picks[i] : null;
        if (i > 0 && Number.isInteger(entryPick) && entryPick >= 0) {
            const fromNode = storyData.nodes[state.path[i - 1]];
            const fromVariant = fromNode ? nodeVariant(fromNode, state.variants[i - 1]) : null;
            const chosen = fromVariant && (fromVariant.choices || [])[entryPick];
            if (chosen) currentResponse = chosen.label;
        }

        // node not implemented
        if (!node) {
            const emptyNode = document.createElement("div");
            emptyNode.className = "story-part";
            emptyNode.innerHTML =
                "<em>Pathway not implemented yet.</em><br>" +
                "This choice points at a page the story does not ship. " +
                "Back returns you to where you were.";
            emptyNode.dataset.speed = config.textSpeed;

            storyContainer.appendChild(emptyNode);
            await fadeText(emptyNode);

            storyContainer.appendChild(redoButton());
            keepView();
            continue;
        }

        // the chapter card (4.27): a live walk into a new chapter
        // announces itself before the step's first line types; the reader
        // can turn the announcements off while the HUD still updates (4.32)
        if (announce && liveRender && !skipMode && settings.chapterAnnouncements !== false) {
            const chapter = chapterForState(state);
            const before = i > 0 ? chapterForState(stepStates[i - 1]) : null;
            if (chapter && chapter !== before) {
                await showChapterCard(chapter, generation);
                if (generation !== renderGeneration) return; // wiped mid-hold
            }
        }

        await renderNode(state, i, node);
    }
    linePacing = false; // the draw (and its parks) is over
    refreshDebug();
    renderHud(); // the bar follows whatever the draw just published (4.5)
}

// the chapter card (4.27): the sticky label announced over a dimmed page,
// owning the draw until it fades; the waits are generation-scoped, so a
// wipe mid-hold leaves the element to the view that replaced it
let chapterCardHolding = false; // advanceOrReveal stands down for the beat
async function showChapterCard(chapter, generation) {
    chapterCardEl.querySelector(".chapter-card-title").textContent = t(chapter);
    chapterCardEl.classList.remove("leaving");
    chapterCardEl.hidden = false;
    chapterCardHolding = true;
    renderHud(); // the bar agrees with the card from the first frame
    const configured = Number(config.nodeTransitionTime);
    const dur = scaledMs(Number.isFinite(configured) ? configured : 400);
    await wait(dur + 1000); // the beat is the announcement, not the motion
    if (generation !== renderGeneration) return;
    chapterCardEl.classList.add("leaving");
    await wait(dur);
    if (generation !== renderGeneration) return;
    chapterCardEl.hidden = true;
    chapterCardEl.classList.remove("leaving");
    chapterCardHolding = false;
}

// run a transition, publish the new state, draw whatever it entered
async function applyAndRender(action) {
    liveRender = true; // this pass may grant meta (4.3); replay never does
    pendingUnlocks = []; // stale queue entries never leak into a grant (4.3)
    cancelCountdown(); // a transition of any kind ends the running clock
    const pathBefore = (currentState || emptyState()).path.length;
    const result = applyTransition(currentState || emptyState(), action);
    if (!result.steps.length) return;
    grantUnlocks(); // live transitions only; replay is silenced (design 4.3)
    recordEnding(result.state);
    stopSkipAtUnread(pathBefore, result.state);
    const from = result.steps[0].index;
    stepStates = stepStates.slice(0, from);
    for (const step of result.steps) stepStates.push(step.state);
    currentState = result.state;
    saveStateToURL(result.state);
    renderHud(); // the HUD repaints as the state lands, not when the draw finishes (4.32)
    await renderForward(from, true);
}

// wipe every trace of the previous run so a re-render starts clean
function clearView() {
    renderGeneration++;
    liveRender = false; // whatever was drawing is dead: it grants nothing now
    // a chapter card dies with the view it was announcing (4.27)
    chapterCardHolding = false;
    chapterCardEl.hidden = true;
    chapterCardEl.classList.remove("leaving");
    storyHistory = [];
    journalEntries = []; // the wiped run's journal dies with its lines (4.26)
    refreshJournalList();
    lastHistorySer = null;
    rollbackCarry = null;
    disarmRollbackGate(); // a parked rollback walk dies with the wiped page
    wakeLineParks(); // so does a parked textbox line (4.21)
    linePacing = false;
    lineDone = false;
    updateRollbackButton();
    skipMode = false;
    // the wiped page's mode dies with it: back to the reader's override
    // or the author's default
    setPresentation(nodePresentation(null));
    cancelAutoAdvance();
    cancelCountdown(); // the wiped page's clock dies with it (4.5)
    // a parked mid-node pick belongs to the wiped page: let its walk stop
    if (pendingInlinePick) pendingInlinePick.cancel("stop");
    // an unanswered /input belongs to the wiped page too (design 4.6)
    cancelPendingInput();
    stepStates = [];
    currentState = emptyState();
    currentResponse = null; // the wiped run's response dies with it (4.4)
    appliedImage = null;
    sceneImage.style.opacity = 0;
    sceneImage.style.backgroundImage = "";
    scenePic.src = "";
    // the stage belongs to the wiped run too (design 4.7)
    stageSprites.clear();
    spriteLayer.replaceChildren();
    spriteEntry = "off"; // the wiped run's entry style dies with its markers (4.13)
    voiceName = null; // the wiped run's blip dies with its markers (4.8)
    for (const entry of [...pendingWaits]) entry.finish();

    storyContainer.innerHTML = "";
    document.body.style.background = config.backgroundColour || "#111";
    storyContainer.style.color = config.textColour || "#eee";
    weatherCanvas.className = "";
    stopAmbience(); // the bed is line state: the wiped run rebuilds it (4.24)
    effectOverlay.style.setProperty("--focus-size", "105%");
    // the scene look dies with the wiped run too (design 4.14)
    atmosphere = null;
    atmosphereStrength = 1;
    accent = null;
    accentStrength = 1;
    cinemaBars = false;
    applyAtmosphere();
    applyAccent();
    applyBars();
    refreshDebug();
}

async function resetStory() {
    clearView();
    liveRender = true; // a fresh run is the live path (4.3)
    hideTitle();
    stopMusic();

    const result = applyTransition(emptyState(), { type: "start" });
    pendingUnlocks = [];
    grantUnlocks();
    recordEnding(result.state);

    // the first node gets its own history entry so Back walks
    // title -> first node -> choice -> ... instead of jumping from a
    // choice straight back to the title
    stepStates = [result.state];
    currentState = result.state;
    saveStateToURL(result.state);
    renderHud(); // the HUD repaints as the state lands (4.32)

    return renderForward(0, true);
}

// the browser Back button should walk the choices back
window.addEventListener("popstate", () => {
    if (!storyData) return;
    const state = loadStateFromURL();
    clearView();
    if (!state.path.length) {
        currentState = emptyState(); // nothing sits behind the title now
        updateBackButton();
        showTitle();
        refreshHistoryList();
        refreshThreadsList();
        refreshJournalList();
        return;
    }
    hideTitle();
    // replay from empty: same seed, same choices, so every intermediate
    // state re-derives exactly as the original run produced it
    stepStates = computeStepStates(state);
    currentState = stepStates[stepStates.length - 1] || state;
    writeAutosave(currentState);
    updateBackButton();
    renderForward(0).then(refreshHistoryList).then(refreshThreadsList).then(refreshJournalList).catch(e => error(e.message));
});

// a hidden tab holds the countdown like an open panel does (design 4.5)
document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") pauseCountdown();
    else if (!document.querySelector(".panel:not([hidden])")) resumeCountdown();
});

// ---- persistence helpers -------------------------------------------------
// localStorage can be unavailable (private mode, file://), so every access
// goes through these rather than throwing mid-story
function readStore(key, fallback = null) {
    try {
        const raw = window.localStorage.getItem(key);
        return raw === null ? fallback : JSON.parse(raw);
    } catch {
        return fallback;
    }
}

function writeStore(key, value) {
    try {
        window.localStorage.setItem(key, JSON.stringify(value));
    } catch {
        // a story that cannot persist its settings still has to run
    }
}

function removeStore(key) {
    try {
        window.localStorage.removeItem(key);
    } catch {
        // same as writeStore: private mode never blocks the story
    }
}

const SAVES_KEY = "vn-template.saves";
const SETTINGS_KEY = "vn-template.settings.v2";
const META_KEY = "vn-template.meta";
const AUTOSAVE_KEY = "vn-template.autosave";

// autosave (design 4.4): every state move parks the blob under its own key
// so a fresh visit can offer Continue; an empty path never overwrites a run
function writeAutosave(state) {
    if (config.autosave === false || settings.autosave === false) return;
    if (!state || !state.path.length) return;
    writeStore(AUTOSAVE_KEY, { ...state, savedAt: Date.now() });
}

function readAutosave() {
    if (config.autosave === false || settings.autosave === false) return null;
    const saved = readStore(AUTOSAVE_KEY);
    return saved && Array.isArray(saved.path) && saved.path.length ? saved : null;
}

// ---- persistent meta (design 4.3) ------------------------------------------
// achievements, endings, playtime and the recap live outside the state blob:
// a shared link carries the run, never the reader's badges. applyEffect queues
// unlocks here; only the live path drains them (replayingMeta silences replay)
const META_DEFAULTS = { endings: [], achievements: [], unlocks: {}, read: [], lastRun: null, playtime: 0 };
let metaCache = null;
let pendingUnlocks = [];
let replayingMeta = false;

function loadMeta() {
    if (!metaCache) {
        let stored = readStore(META_KEY, {});
        // testing hook (design 4.2): ?meta= seeds the badges for headless
        // checks and gallery screenshots; never part of a shared link
        const override = new URLSearchParams(window.location.search).get("meta");
        if (override) {
            try {
                const parsed = decodeState(override);
                stored =
                    parsed && typeof parsed === "object" && !Array.isArray(parsed)
                        ? parsed
                        : {};
            } catch {
                stored = {};
            }
        }
        metaCache = { ...META_DEFAULTS, ...stored };
    }
    return metaCache;
}

function saveMeta() {
    writeStore(META_KEY, loadMeta());
}

function grantUnlocks() {
    if (!pendingUnlocks.length) return;
    const meta = loadMeta();
    let newest = null;
    const gates = config.unlocks || {};
    const badges = config.achievements || {};
    for (const id of pendingUnlocks) {
        let granted = false;
        if (id in gates && !meta.unlocks[id]) {
            // a persistent content gate (4.3): its own registry
            meta.unlocks[id] = true;
            granted = true;
        }
        if (id in badges && !meta.achievements.includes(id)) {
            meta.achievements.push(id);
            granted = true;
        }
        if (granted) newest = id;
    }
    pendingUnlocks = [];
    saveMeta();
    if (newest) showGrantToast(newest);
}

// an ending only counts with an empty call stack (design 1.9/4.3)
function recordEnding(state) {
    const id = state.path.length ? state.path[state.path.length - 1] : null;
    const node = id ? storyData.nodes[id] : null;
    if (!node || !node.end || state.call.length) return;
    const meta = loadMeta();
    if (!meta.endings.includes(id)) {
        meta.endings.push(id);
        saveMeta();
    }
}

let toastTimer = null;
function showToast(text) {
    const toast = document.getElementById("achievement-toast");
    if (!toast) return;
    toast.textContent = text;
    toast.hidden = false;
    // design 4.13: re-arm the pop on every grant - the old cardIn ran once at
    // page load while the toast sat hidden; reduced motion just appears
    if (!motionReduced()) {
        toast.classList.remove("pop");
        void toast.offsetWidth;
        toast.classList.add("pop");
    }
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
        toast.hidden = true;
        toast.classList.remove("pop");
    }, 4000);
}

function showAchievementToast(id) {
    const title = (config.achievements || {})[id] || id;
    showToast(`Achievement unlocked: ${title}`);
}

// a content gate announces itself as Unlocked, a badge as Achievement (4.3)
function showGrantToast(id) {
    const gates = config.unlocks || {};
    if (id in gates) showToast(`Unlocked: ${gates[id]}`);
    else showAchievementToast(id);
}

// a node counts as read once its text fully revealed on the live path; a
// mid-node exit takes the id back out, the rest never showed (design 4.4)
function markRead(nodeId, revealed) {
    if (!nodeId) return;
    const meta = loadMeta();
    const has = meta.read.includes(nodeId);
    if (revealed === has) return;
    meta.read = revealed ? [...meta.read, nodeId] : meta.read.filter(id => id !== nodeId);
    saveMeta();
}

function renderExtras() {
    const meta = loadMeta();
    const endings = (storyData && storyData.meta && storyData.meta.endings) || [];
    const reached = id => meta.endings.includes(id);

    const count = document.getElementById("gallery-count");
    if (count) count.textContent = `${endings.filter(e => reached(e.id)).length}/${endings.length}`;
    const list = document.getElementById("gallery-list");
    if (list) {
        list.innerHTML = endings.length ? "" : '<li class="locked">none yet</li>';
        for (const entry of endings) {
            const li = document.createElement("li");
            const got = reached(entry.id);
            li.className = got ? "done" : "locked";
            if (!got) {
                li.textContent = "???";
                list.appendChild(li);
                continue;
            }
            // shots.py thumbnail (design 4.2/4.3): a missing file drops the
            // tag on error and the title alone carries the row
            const img = document.createElement("img");
            img.className = "gallery-thumb";
            img.src = `images/endings/${entry.id}.png`;
            img.alt = "";
            img.addEventListener("error", () => img.remove());
            li.appendChild(img);
            const title = document.createElement("span");
            title.textContent = t(entry.title);
            li.appendChild(title);
            list.appendChild(li);
        }
    }

    const achievements = config.achievements || {};
    const alist = document.getElementById("achievements-list");
    if (alist) {
        alist.innerHTML = Object.keys(achievements).length ? "" : '<li class="locked">none yet</li>';
        for (const [id, title] of Object.entries(achievements)) {
            const li = document.createElement("li");
            const has = meta.achievements.includes(id);
            li.className = has ? "done" : "locked";
            li.textContent = has ? title : "???";
            alist.appendChild(li);
        }
    }

    // content gates list exactly like badges: title behind ??? until the
    // reader's own meta holds the grant (4.3)
    const gates = config.unlocks || {};
    const glist = document.getElementById("unlocks-list");
    if (glist) {
        glist.innerHTML = Object.keys(gates).length ? "" : '<li class="locked">none yet</li>';
        for (const [id, title] of Object.entries(gates)) {
            const li = document.createElement("li");
            const has = Boolean(meta.unlocks[id]);
            li.className = has ? "done" : "locked";
            li.textContent = has ? title : "???";
            glist.appendChild(li);
        }
    }
}

function updateRecap() {
    const recap = document.getElementById("title-recap");
    if (!recap) return;
    const meta = loadMeta();
    if (!meta.lastRun || !meta.lastRun.title) {
        recap.hidden = true;
        return;
    }
    const endings = (storyData && storyData.meta && storyData.meta.endings) || [];
    const got = endings.filter(e => meta.endings.includes(e.id)).length;
    const when = new Date(meta.lastRun.at || Date.now()).toLocaleString();
    const path = meta.lastRun.path || [];
    const lastId = path.length ? path[path.length - 1] : null;
    const lastNode = lastId && storyData ? storyData.nodes[lastId] : null;
    const verb = lastNode && lastNode.end ? "finished" : "stopped at";
    const chapters = chaptersOf(path);
    const route = chapters.length ? ` Route: ${chapters.map(t).join(" > ")}.` : "";
    recap.textContent =
        `Welcome back - your last run ${verb} "${t(meta.lastRun.title)}" on ${when}.` +
        route +
        ` Endings ${got}/${endings.length}, achievements ${meta.achievements.length}`;
    recap.hidden = false;
}

// the chapters a route passed, consecutive repeats collapsed (design 4.5);
// derived from the stored path, so old lastRun blobs read the same as new
function chaptersOf(path) {
    const chapters = [];
    for (const id of path) {
        const node = storyData && storyData.nodes[id];
        if (node && node.chapter && chapters[chapters.length - 1] !== node.chapter) {
            chapters.push(node.chapter);
        }
    }
    return chapters;
}

// the sticky chapter of the last node on the path that set one (design 4.5):
// derived, never stored, so replay, Back and jumps all re-derive it
function chapterForState(state) {
    if (!storyData || !state || !Array.isArray(state.path)) return null;
    let chapter = null;
    for (const id of state.path) {
        const node = storyData.nodes[id];
        if (node && node.chapter) chapter = node.chapter;
    }
    return chapter;
}

function renderHud() {
    const hud = document.getElementById("hud");
    if (!hud) return;
    hud.textContent = "";
    if (storyData && currentState && currentState.path.length) {
        const chapter = chapterForState(currentState);
        if (chapter) {
            const label = document.createElement("span");
            label.className = "hud-chapter";
            label.textContent = t(chapter);
            hud.appendChild(label);
        }
        // design 4.30: hud_bars draws the listed vars as bars after the text
        // entries - numbers only, both ends of the fill clamped to the max,
        // and a bad max or an unset var simply leaves the slot out
        const bars =
            config.hud_bars && typeof config.hud_bars === "object" && !Array.isArray(config.hud_bars)
                ? Object.entries(config.hud_bars)
                : [];
        // a var in both lists draws as its bar only: one slot, not two (4.30)
        const barNames = new Set(bars.map(([name]) => name));
        const names = Array.isArray(config.hud) ? config.hud : [];
        for (const name of names) {
            if (!currentState.vars || !(name in currentState.vars)) continue;
            if (barNames.has(name)) continue;
            const value = currentState.vars[name];
            const entry = document.createElement("span");
            entry.className = "hud-var";
            entry.textContent =
                `${name}: ` +
                (typeof value === "boolean" ? (value ? "yes" : "no") : formatVar(value));
            hud.appendChild(entry);
        }
        for (const [name, max] of bars) {
            if (!currentState.vars || !(name in currentState.vars)) continue;
            const value = currentState.vars[name];
            if (typeof value !== "number" || !Number.isFinite(value)) continue;
            if (typeof max !== "number" || !Number.isFinite(max) || max <= 0) continue;
            const shown = Math.min(Math.max(value, 0), max);
            const entry = document.createElement("span");
            entry.className = "hud-bar";
            const label = document.createElement("span");
            label.className = "hud-bar-label";
            label.textContent = name;
            const track = document.createElement("span");
            track.className = "hud-bar-track";
            const fill = document.createElement("span");
            fill.className = "hud-bar-fill";
            fill.style.width = `${Math.round((shown / max) * 100)}%`;
            track.appendChild(fill);
            const amount = document.createElement("span");
            amount.className = "hud-bar-value";
            amount.textContent = `${formatVar(shown)}/${formatVar(max)}`;
            entry.append(label, track, amount);
            hud.appendChild(entry);
        }
        // mood/relationship pills live in the side rail (not this bar):
        // only entities present in the current node (its pov or anyone
        // who speaks in it), so a chapter about four people does not
        // carry pills for the whole cast. Clicking opens the dock.
        const rail = document.getElementById("state-rail");
        if (rail) {
            rail.textContent = "";
            const pathNow = currentState.path || [];
            const nodeNow = storyData.nodes[pathNow[pathNow.length - 1]];
            const variantNow = nodeNow?.variants?.[variantIndexFor(currentState, nodeNow, pathNow.length - 1)];
            const present = new Set();
            const collect = obj => {
                if (!obj || typeof obj !== "object") return;
                if (Array.isArray(obj)) { obj.forEach(collect); return; }
                if ((obj.k === "message" || obj.k === "messageUnsent" || obj.k === "pov") && typeof obj.v === "string") {
                    present.add(caseCheck(obj.v));
                }
                Object.values(obj).forEach(collect);
            };
            if (variantNow?.pov) present.add(caseCheck(variantNow.pov));
            collect(variantNow?.lines || []);
            if (present.has("you") && variantNow?.pov) present.add(caseCheck(variantNow.pov));
            const relevant = name => !present.size || present.has(caseCheck(name));
            for (const char of Object.keys(currentState.mood || {})) {
                if (!relevant(char)) continue;
                const result = classifyMood(char, currentState);
                if (result.emotion === "neutral") continue;
                const entry = document.createElement("button");
                entry.type = "button";
                entry.className = "hud-mood";
                entry.textContent = `${result.emoji} ${humanLabel(result.emotion)}`;
                entry.title = `${hintCap(char)}: ${humanLabel(result.emotion)} (${(result.gradation * 100).toFixed(0)}%)`;
                entry.addEventListener("click", () => toggleStatePanel(`mood:${char}`));
                rail.appendChild(entry);
            }
            for (const pair of Object.keys(currentState.relationship || {})) {
                const [a, b] = pair.split(".");
                if (!relevant(a) || !relevant(b)) continue;
                const result = classifyRelationship(a, b, currentState);
                if (result.status === "neutral" && !(result.qualities || []).length) continue;
                const entry = document.createElement("button");
                entry.type = "button";
                entry.className = "hud-rel";
                const qualities = (result.qualities || [])
                    .map(q => ` · ${q.emoji} ${humanLabel(q.name)}`)
                    .join("");
                entry.textContent = `${result.emoji} ${humanLabel(result.status)}${qualities}`;
                entry.title = `${hintCap(a)} → ${hintCap(b)}: ${(result.gradation * 100).toFixed(0)}%`;
                entry.addEventListener("click", () => toggleStatePanel(`rel:${pair}`));
                rail.appendChild(entry);
            }
        }
    }
    hud.hidden = hud.childNodes.length === 0;
    if (statePanelKind) renderStatePanel();
}

// the state aside (mood/relationship detail): docked side panel opened
// from the toolbar State button, listing every active character/pair
// with axis bars (-10..+10, centred) and nearest classifications
let statePanelKind = null;
function axisBarRow(name, value) {
    const row = document.createElement("div");
    row.className = "state-axis";
    const label = document.createElement("span");
    label.className = "state-axis-name";
    label.textContent = name;
    const track = document.createElement("span");
    track.className = "state-axis-track";
    const fill = document.createElement("span");
    fill.className = "state-axis-fill";
    const pct = Math.max(-10, Math.min(10, value));
    fill.style.left = pct >= 0 ? "50%" : `${50 + pct * 5}%`;
    fill.style.width = `${Math.abs(pct) * 5}%`;
    track.appendChild(fill);
    const amount = document.createElement("span");
    amount.className = "state-axis-value";
    amount.textContent = String(Math.round(value * 10) / 10);
    row.append(label, track, amount);
    return row;
}
function gradedRows(entries) {
    const wrap = document.createElement("div");
    for (const entry of entries) {
        const row = document.createElement("div");
        row.className = "state-grade";
        row.textContent = `${entry.emoji} ${humanLabel(entry.name)} — ${(entry.gradation * 100).toFixed(0)}%`;
        wrap.appendChild(row);
    }
    return wrap;
}
function stateEntitySection(kind, heading, values, axes, graded, noteText, selected) {
    const section = document.createElement("div");
    section.className = "state-entity" + (selected ? " selected" : "");
    section.id = `state-ent-${kind.replace(/[:.]/g, "-")}`;
    const head = document.createElement("div");
    head.className = "state-panel-head";
    head.textContent = heading;
    section.appendChild(head);
    axes.forEach((axis, i) => section.appendChild(axisBarRow(axis, values[i])));
    section.appendChild(gradedRows(graded));
    if (noteText) {
        const note = document.createElement("div");
        note.className = "state-panel-note";
        note.textContent = noteText;
        section.appendChild(note);
    }
    return section;
}

function renderStatePanel() {
    const panel = document.getElementById("state-panel");
    const body = document.getElementById("state-panel-body");
    if (!panel || !body || !statePanelKind || !currentState) return;
    body.textContent = "";
    const selected = statePanelKind;
    const moodCfg = config.mood || {};
    const relCfg = config.relationship || {};
    // only relevant (active) entities: non-neutral classifications, the
    // docked counterpart of the HUD chips
    for (const char of Object.keys(currentState.mood || {})) {
        const result = classifyMood(char, currentState);
        if (result.emotion === "neutral") continue;
        const values = getMoodAxes(char, currentState);
        const threshold = moodCfg.threshold || 15;
        const graded = Object.entries(moodCfg.emotions || {})
            .map(([name, data]) => ({
                name,
                emoji: data.emoji || "\u{1F610}",
                gradation: Math.max(0, 1 - distanceToCentroid(values, data.centroid) / threshold),
            }))
            .filter(entry => entry.gradation > 0)
            .sort((x, y) => y.gradation - x.gradation)
            .slice(0, 5);
        body.appendChild(
            stateEntitySection(
                `mood:${char}`,
                `${hintCap(char)} — ${result.emoji} ${humanLabel(result.emotion)} (${(result.gradation * 100).toFixed(0)}%)`,
                values,
                moodCfg.axes || [],
                graded,
                "",
                selected === `mood:${char}`,
            ),
        );
    }
    for (const pair of Object.keys(currentState.relationship || {})) {
        const [a, b] = pair.split(".");
        const result = classifyRelationship(a, b, currentState);
        if (result.status === "neutral" && !(result.qualities || []).length) continue;
        const values = getRelationshipAxes(a, b, currentState);
        const threshold = relCfg.threshold || 15;
        const qualities = (result.qualities || []).map(q => ` · ${q.emoji} ${humanLabel(q.name)}`).join("");
        const state = currentState;
        const unlocked = data => !data.requires || data.requires.every(flag => state.vars && state.vars[flag]);
        const graded = Object.entries(relCfg.statuses || {})
            .filter(([, data]) => (data.kind === "quality" ? true : unlocked(data)))
            .map(([name, data]) => ({
                name,
                emoji: data.emoji || "\u2753",
                gradation: Math.max(0, 1 - distanceToCentroid(values, data.centroid) / threshold),
            }))
            .filter(entry => entry.gradation > 0)
            .sort((x, y) => y.gradation - x.gradation)
            .slice(0, 6);
        body.appendChild(
            stateEntitySection(
                `rel:${pair}`,
                `${hintCap(a)} → ${hintCap(b)}: ${result.emoji} ${humanLabel(result.status)}${qualities}`,
                values,
                relCfg.axes || [],
                graded,
                graded === graded && pair === Object.keys(currentState.relationship || {})[0]
                    ? "Labels are gated: lovers, married, situationship and the rest only appear once the story has earned them. Qualities (distant, thriving…) describe how things stand right now."
                    : "",
                selected === `rel:${pair}`,
            ),
        );
    }
    if (!body.childNodes.length) {
        body.textContent = "No active moods or relationships yet.";
    }
    const target = body.querySelector(`#state-ent-${selected.replace(/[:.]/g, "-")}`);
    if (target) target.scrollIntoView({ block: "nearest" });
}
function toggleStatePanel(kind) {
    const panel = document.getElementById("state-panel");
    if (!panel) return;
    if (statePanelKind === kind) {
        statePanelKind = null;
        panel.hidden = true;
        return;
    }
    statePanelKind = kind;
    panel.hidden = false;
    renderStatePanel();
}

// saved on unload so the title screen can greet the next visit (design 4.3)
function saveLastRun() {
    const meta = loadMeta();
    const id = currentState && currentState.path.length ? currentState.path[currentState.path.length - 1] : "";
    const node = id && storyData ? storyData.nodes[id] : null;
    meta.lastRun = {
        path: currentState ? currentState.path : [],
        at: Date.now(),
        title: node ? node.title || id : "",
    };
    saveMeta();
}

window.addEventListener("pagehide", saveLastRun);

// playtime only advances while the tab is visible; flush every ten seconds
let playtimeVisible = 0;
setInterval(() => {
    if (document.visibilityState !== "visible") return;
    const meta = loadMeta();
    meta.playtime = (meta.playtime || 0) + 1;
    if (++playtimeVisible % 10 === 0) saveMeta();
}, 1000);

function motionReduced() {
    return settings.reduceMotion || reduceMotion.matches;
}

function loadSettings() {
    const stored = readStore(SETTINGS_KEY, {});
    settings.textSpeed = Number.isFinite(stored.textSpeed) ? stored.textSpeed : null;
    settings.reduceMotion = stored.reduceMotion === true;
    settings.highContrast = stored.highContrast === true;
    settings.volume = Number.isFinite(stored.volume) ? Math.min(1, Math.max(0, stored.volume)) : 0.5;
    settings.muted = stored.muted === true;
    settings.autoRead = stored.autoRead !== false; // on by default (4.25)
    settings.timedChoices = stored.timedChoices !== false;
    // design 4.22: the choice layout pair, off unless asked for (instant
    // choices left with the group fade in 4.25)
    settings.compactChoices = stored.compactChoices === true;
    settings.wideChoices = stored.wideChoices === true;
    // design 4.9: only a code the story actually ships can come back
    settings.lang = typeof stored.lang === "string" ? stored.lang : null;
    // design 4.6: 80-160% in steps of 5, whatever an older store held
    const font = Number.isFinite(stored.fontSize) ? stored.fontSize : 100;
    settings.fontSize = Math.min(160, Math.max(80, Math.round(font / 5) * 5));
    // the settings bench (4.32): every override defaults to null = follow
    settings.presentation =
        stored.presentation === "book" || stored.presentation === "textbox" ? stored.presentation : null;
    settings.typewriter = typeof stored.typewriter === "boolean" ? stored.typewriter : null;
    settings.autosave = typeof stored.autosave === "boolean" ? stored.autosave : null;
    settings.chapterAnnouncements = stored.chapterAnnouncements !== false;
    settings.transitionSpeed = Number.isFinite(stored.transitionSpeed)
        ? Math.min(100, Math.max(0, stored.transitionSpeed))
        : null;
    settings.blipVolume = Number.isFinite(stored.blipVolume)
        ? Math.min(100, Math.max(0, stored.blipVolume))
        : 100;
    settings.accentColour = typeof stored.accentColour === "string" ? stored.accentColour : null;
    settings.storyFont =
        stored.storyFont === "sans" || stored.storyFont === "mono" ? stored.storyFont : null;
    settings.debugView = stored.debugView === true;
}

function applyFontScale() {
    document.documentElement.style.setProperty("--story-font-scale", String(settings.fontSize / 100));
}

function applySettings() {
    if (settings.textSpeed !== null) config.textSpeed = settings.textSpeed;
    document.body.classList.toggle("high-contrast", settings.highContrast);
    document.body.classList.toggle("compact-choices", settings.compactChoices);
    document.body.classList.toggle("wide-choices", settings.wideChoices);
    applyFontScale();
    applyTheme(); // accent, font and entrance duration follow the overrides (4.32)
    window.vnTransitionScale = transitionScale(); // the weather fades read it (4.32)
    for (const track of [...bgmTracks, ...ambTracks]) track.volume = musicVolume();
}

// jump-to-step (design 4.4): an entry names the step it was drawn in, and
// that step's snapshot is the same blob Back and a save select
// repaint the history panel once a jump or a Back has rewritten the story
function refreshHistoryList() {
    const panel = document.getElementById("history-panel");
    if (panel && !panel.hidden) renderHistoryList();
}

function historyFirstText(variant, ctx) {
    for (let i = 0; i < (variant?.lines || []).length; i++) {
        const entry = variant.lines[i];
        if (!entry || !entry.length) continue;
        const key = keyTokens([entry], ctx, i).trim();
        if (!key) continue;
        const text = t(key, ctx.state.vars).replace(/\s+/g, " ").trim();
        if (!text) continue;
        return text.length > 110 ? `${text.slice(0, 107)}…` : text;
    }
    return "";
}

// the history panel is a concise record, not a transcript: one authored
// (or first-line) summary per visited node, chapter heads, and a line
// for each choice taken. Line snapshots still exist underneath for
// rollback; clicking a summary lands on that node's first line.
function renderHistoryList(follow = false) {
    const list = document.getElementById("history-list");
    const panel = document.getElementById("history-panel");
    const stick = follow || panel.scrollHeight - panel.scrollTop - panel.clientHeight < 40;
    list.textContent = "";
    const path = (currentState && currentState.path) || [];
    if (!path.length || !storyHistory.length || !storyData) {
        const li = document.createElement("li");
        li.className = "history-empty";
        li.textContent = "Nothing read yet.";
        list.appendChild(li);
        return;
    }
    const current = path.length - 1;
    const query = (document.getElementById("history-search")?.value || "").trim().toLowerCase();
    const firstEntryOfStep = step => storyHistory.findIndex(entry => entry.step === step);
    const items = [];
    let lastChapter = null;
    let group = -1;
    const jumpRow = (li, step) => {
        const idx = firstEntryOfStep(step);
        if (idx < 0 || step === current) {
            if (step === current) li.classList.add("history-current");
            return;
        }
        li.classList.add("jumpable");
        li.tabIndex = 0;
        li.setAttribute("role", "button");
        li.title = "Jump back to this part";
        const go = () => rollbackTo(idx);
        li.addEventListener("click", go);
        li.addEventListener("keydown", e => {
            if (e.key !== "Enter" && e.key !== " ") return;
            e.preventDefault();
            e.stopPropagation();
            go();
        });
    };
    path.forEach((nodeId, step) => {
        const node = storyData.nodes[nodeId];
        if (!node) return;
        const variant = node.variants[variantIndexFor(currentState, node, step)] || node.variants[0];
        if (!variant) return;
        if (node.chapter && node.chapter !== lastChapter) {
            group++;
            const head = document.createElement("li");
            head.className = "history-head";
            head.textContent = t(node.chapter);
            items.push({ el: head, head: true, group });
        }
        lastChapter = node.chapter || lastChapter;
        const histCtx = {
            state: currentState,
            nodeId,
            visitNumber: Math.max(0, (currentState.visits?.[nodeId] || 1) - 1),
        };
        const summary = variant.history
            ? t(variant.history)
            : historyFirstText(variant, histCtx);
        const li = document.createElement("li");
        li.classList.add("history-node");
        const title = document.createElement("span");
        title.className = "history-node-title";
        title.textContent = t(node.title) || nodeId;
        li.appendChild(title);
        if (summary) {
            const body = document.createElement("span");
            body.className = "history-node-summary";
            body.textContent = ` — ${summary}`;
            li.appendChild(body);
        }
        jumpRow(li, step);
        items.push({ el: li, head: false, group, text: li.textContent });
        // inline choices taken inside this node
        for (const pick of (currentState.inline?.[step] || [])) {
            const block = findInlineBlock(variant.lines, pick.b);
            const label = block?.choices?.[pick.c]?.label;
            if (!label) continue;
            const row = document.createElement("li");
            row.className = "history-choice history-echo";
            row.textContent = `↳ ${t(label)}`;
            jumpRow(row, step);
            items.push({ el: row, head: false, group, text: row.textContent });
        }
        // the end-of-node choice that left this node (recorded on the
        // next step's entry pick)
        const endPick = currentState.picks?.[step + 1];
        if (Number.isInteger(endPick) && variant.choices?.[endPick]?.label) {
            const row = document.createElement("li");
            row.className = "history-choice history-echo";
            row.textContent = `↳ ${t(variant.choices[endPick].label)}`;
            jumpRow(row, step + 1);
            items.push({ el: row, head: false, group, text: row.textContent });
        }
    });
    const kept = items.map(
        item => !query || (!item.head && item.text.toLowerCase().includes(query))
    );
    for (let i = 0; i < items.length; i++) {
        if (items[i].head) kept[i] = !query || items.slice(i + 1).some(
            (next, j) => next.group === items[i].group && kept[i + 1 + j]
        );
    }
    if (query && !items.some((item, i) => !item.head && kept[i])) {
        const li = document.createElement("li");
        li.className = "history-empty";
        li.textContent = "No entries match.";
        list.appendChild(li);
        return;
    }
    for (let i = 0; i < items.length; i++) {
        if (kept[i]) list.appendChild(items[i].el);
    }
    if (stick) panel.scrollTop = panel.scrollHeight;
}

// the thread tracker (4.17): repaint only while the panel is open, the
// same discipline as the history list it sits next to
function refreshThreadsList() {
    const panel = document.getElementById("threads-panel");
    if (panel && !panel.hidden) renderThreadsList();
}

function refreshJournalList() {
    const panel = document.getElementById("journal-panel");
    if (panel && !panel.hidden) renderJournalList();
}

function renderJournalList() {
    const list = document.getElementById("journal-list");
    list.textContent = "";
    if (!journalEntries.length) {
        const li = document.createElement("li");
        li.className = "journal-empty";
        li.textContent = "No journal entries yet.";
        list.appendChild(li);
        return;
    }
    // read order, oldest first - the list is the run's own record (4.26)
    for (const text of journalEntries) {
        const li = document.createElement("li");
        li.innerHTML = text;
        list.appendChild(li);
    }
}

function renderThreadsList() {
    const list = document.getElementById("threads-list");
    list.textContent = "";
    const threads = (currentState && currentState.threads) || {};
    const ids = Object.keys(threads);
    if (!ids.length) {
        const li = document.createElement("li");
        li.className = "threads-empty";
        li.textContent = "No plot threads yet.";
        list.appendChild(li);
        return;
    }
    // open first, done after, insertion order inside each group (4.17)
    for (const id of ids.filter(key => !threads[key].done)) {
        const li = document.createElement("li");
        const beats = threads[id].n;
        li.textContent = `${id} - ${beats} ${beats === 1 ? "beat" : "beats"}`;
        list.appendChild(li);
    }
    for (const id of ids.filter(key => threads[key].done)) {
        const li = document.createElement("li");
        li.className = "thread-done";
        li.textContent = `${id} - done`;
        list.appendChild(li);
    }
}

// restore a save (or a shared link) by replaying it from empty, the same
// way popstate does; returns the render so a caller can repaint once done.
// historyTarget (rollback, 4.4) parks the walk once that many entries exist;
// carry reattaches that many entries' snapshots to the rebuild (4.4 P12)
function restoreState(restored, historyTarget, carry) {
    clearView();
    rollbackCarry = carry || null;
    // gates only ever come from this reader's own meta (4.3): a snapshot
    // from before a grant never closes one, a replayed shared link never
    // opens one the reader has not earned
    restored.unlocks = { ...(loadMeta().unlocks || {}) };
    if (!restored.path.length) {
        updateBackButton();
        updateRollbackButton();
        showTitle();
        return Promise.resolve();
    }
    hideTitle();
    const url = new URL(window.location);
    url.searchParams.set("state", encodeState(restored));
    window.history.pushState(null, "", url);
    writeAutosave(restored);
    if (historyTarget) armRollbackGate(historyTarget);
    const gate = rollbackGate;
    stepStates = computeStepStates(restored);
    currentState = stepStates[stepStates.length - 1] || restored;
    renderHud(); // load, rollback and jump repaint as the state lands (4.32)
    updateBackButton();
    updateRollbackButton();
    return renderForward(0)
        .then(() => {
            // the walk finished without reaching the target: never leave a
            // gate armed to trip on some later live line - but a newer
            // rollback owns its gate now, so only clear our own
            if (gate && rollbackGate === gate) disarmRollbackGate();
        })
        .catch(e => error(e.message));
}

// the stage as a save-row thumbnail (design 4.4): background colour, the
// scene image cover-fitted, sprites bottom-aligned in their slots; CSS
// dressing (glow, flip, slide, weather) stays out of the raster - the
// thumb approximates the stage, it does not mirror it. With no scene and
// no sprites the excerpt draws into the swatch instead (4.37), so a
// text-only page previews as itself
function captureStage(excerpt = "") {
    const W = 160;
    const H = 90;
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");
    let bg = getComputedStyle(sceneImage).backgroundColor;
    if (!bg || bg === "transparent" || bg === "rgba(0, 0, 0, 0)") {
        bg = getComputedStyle(document.body).backgroundColor || "#000";
        if (bg === "transparent" || bg === "rgba(0, 0, 0, 0)") bg = "#000";
    }
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
    const hasScene = appliedImage && scenePic.complete && scenePic.naturalWidth;
    if (hasScene) {
        const scale = Math.max(W / scenePic.naturalWidth, H / scenePic.naturalHeight);
        const dw = scenePic.naturalWidth * scale;
        const dh = scenePic.naturalHeight * scale;
        ctx.drawImage(scenePic, (W - dw) / 2, (H - dh) / 2, dw, dh);
    }
    // sprites mirror the CSS slots: bottom-aligned, 4% inset, capped at
    // 75% of the thumb's height and 40% of its width (4.7's72vh/40vw)
    let drewSprite = false;
    for (const entry of stageSprites.values()) {
        const img = entry.img;
        if (!img.complete || !img.naturalWidth) continue;
        if (parseFloat(img.style.opacity || "1") === 0) continue;
        drewSprite = true;
        let dh = H * 0.75;
        let dw = img.naturalWidth * (dh / img.naturalHeight);
        if (dw > W * 0.4) {
            dw = W * 0.4;
            dh = img.naturalHeight * (dw / img.naturalWidth);
        }
        let x;
        if (img.classList.contains("left")) x = W * 0.04;
        else if (img.classList.contains("right")) x = W - W * 0.04 - dw;
        else x = (W - dw) / 2;
        ctx.drawImage(img, x, H - dh, dw, dh);
    }
    if (!hasScene && !drewSprite && excerpt) {
        // theme text on the stage colour, wrapped to the swatch (4.37)
        const ink =
            getComputedStyle(document.documentElement).getPropertyValue("--text").trim() ||
            "#e8e6e3";
        const stack = getComputedStyle(document.documentElement).getPropertyValue("--font").trim();
        ctx.fillStyle = ink;
        ctx.font = `10px ${stack || "sans-serif"}`; // an invalid stack keeps the default
        ctx.textBaseline = "top";
        const lines = [];
        let line = "";
        for (const word of excerpt.split(/\s+/).filter(Boolean)) {
            const test = line ? `${line} ${word}` : word;
            if (line && ctx.measureText(test).width > W - 12) {
                lines.push(line);
                line = word;
            } else {
                line = test;
            }
        }
        if (line) lines.push(line);
        for (const [i, text] of lines.slice(0, 5).entries()) ctx.fillText(text, 6, 7 + i * 14);
    }
    const url = canvas.toDataURL("image/webp", 0.7);
    return url.startsWith("data:image/webp") ? url : canvas.toDataURL("image/jpeg", 0.7);
}

// the newest line read, plain and capped, for the save row's middle line
// and the text-fallback swatch (4.37)
function historyExcerpt() {
    const entry = storyHistory[storyHistory.length - 1];
    if (!entry || !entry.html) return "";
    const holder = document.createElement("div");
    holder.innerHTML = entry.html;
    const text = (holder.textContent || "").replace(/\s+/g, " ").trim();
    return text.length > 140 ? `${text.slice(0, 139)}…` : text;
}

// the blob a slot keeps: the state plus the things its row shows
// (design 4.4) - which node, how far you had played, when you saved it
// and what the stage looked like then
function slotPayload(state) {
    const id = state.path.length ? state.path[state.path.length - 1] : null;
    const node = id && storyData ? storyData.nodes[id] : null;
    const excerpt = historyExcerpt();
    return {
        ...state,
        savedAt: Date.now(),
        title: node ? node.title || id : "",
        chapter: chapterForState(state) || "",
        excerpt,
        playtime: loadMeta().playtime || 0,
        thumb: captureStage(excerpt),
    };
}

function formatPlayed(total) {
    const seconds = Math.max(0, Math.floor(Number(total) || 0));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    const rest = seconds % 60;
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(rest).padStart(2, "0")}`;
}

// Ctrl+S / Cmd+S (design 4.4): slot 0, no panel, no browser save dialog
function writeQuicksave() {
    if (!storyData || !currentState || !currentState.path.length) return false;
    const saves = readStore(SAVES_KEY, {});
    saves[0] = slotPayload(currentState);
    writeStore(SAVES_KEY, saves);
    renderSaveSlots();
    showToast("Quicksaved");
    return true;
}

// Ctrl+Shift+S / Cmd+Shift+S: put the story back where the quicksave had it
function loadQuicksave() {
    const slot = readStore(SAVES_KEY, {})[0];
    if (!slot) {
        showToast("No quicksave to load");
        return false;
    }
    closeAllPanels();
    restoreState(sanitizeState(slot)).then(refreshHistoryList).then(refreshThreadsList).then(refreshJournalList);
    showToast("Quicksave loaded");
    return true;
}

function renderSaveSlots() {
    const wrap = document.getElementById("save-slots");
    wrap.textContent = "";
    const saves = readStore(SAVES_KEY, {});

    // slot 0 is the quicksave row, the numbered slots are the manual ones
    for (let i = 0; i <= 3; i++) {
        const slot = document.createElement("div");
        slot.className = "save-slot";
        const label = i === 0 ? "Quicksave" : `Slot ${i}`;
        const data = saves[i];

        // the stage snapshot (4.4); an empty slot or an older build's save
        // shows the frame alone
        const hasThumb =
            data && typeof data.thumb === "string" && data.thumb.startsWith("data:image/");
        const thumb = document.createElement(hasThumb ? "img" : "div");
        thumb.className = hasThumb ? "save-thumb" : "save-thumb empty";
        if (hasThumb) {
            thumb.src = data.thumb;
            thumb.alt = "";
        } else {
            thumb.setAttribute("aria-hidden", "true");
        }
        slot.appendChild(thumb);

        const info = document.createElement("div");
        info.className = "save-info";

        const title = document.createElement("span");
        title.className = "save-title";
        if (data && data.title) title.textContent = `${label} - ${t(data.title)}`;
        else if (data) title.textContent = label;
        else title.textContent = `${label} - empty`;
        info.appendChild(title);

        if (data) {
            // the middle line (4.37): the chapter and the line you were
            // reading; a slot from an older build simply skips it
            const detailBits = [];
            if (data.chapter) detailBits.push(t(data.chapter));
            if (data.excerpt) detailBits.push(data.excerpt);
            if (detailBits.length) {
                const detail = document.createElement("span");
                detail.className = "save-detail";
                detail.textContent = detailBits.join(" - ");
                info.appendChild(detail);
            }
            // what the row shows: size, playtime and when it was written (4.4)
            const meta = document.createElement("span");
            meta.className = "save-meta";
            const steps = Array.isArray(data.path) ? data.path.length : 0;
            const bits = [`${steps} step${steps === 1 ? "" : "s"}`];
            if (Number.isFinite(data.playtime)) bits.push(`played ${formatPlayed(data.playtime)}`);
            if (data.savedAt) bits.push(`saved ${new Date(data.savedAt).toLocaleString()}`);
            meta.textContent = bits.join(" - ");
            info.appendChild(meta);
        }
        slot.appendChild(info);

        const saveBtn = document.createElement("button");
        saveBtn.type = "button";
        saveBtn.textContent = "Save";
        saveBtn.addEventListener("click", () => {
            if (!storyData || !currentState.path.length) return;
            const latest = readStore(SAVES_KEY, {});
            latest[i] = slotPayload(currentState);
            writeStore(SAVES_KEY, latest);
            renderSaveSlots();
        });
        slot.appendChild(saveBtn);

        const loadBtn = document.createElement("button");
        loadBtn.type = "button";
        loadBtn.textContent = "Load";
        loadBtn.disabled = !data;
        loadBtn.addEventListener("click", () => {
            const latest = readStore(SAVES_KEY, {})[i];
            if (!latest) return;
            closeAllPanels();
            restoreState(sanitizeState(latest)).then(refreshHistoryList).then(refreshThreadsList).then(refreshJournalList);
        });
        slot.appendChild(loadBtn);

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.textContent = "Delete";
        delBtn.disabled = !data;
        delBtn.addEventListener("click", () => {
            const latest = { ...readStore(SAVES_KEY, {}) };
            delete latest[i];
            writeStore(SAVES_KEY, latest);
            renderSaveSlots();
        });
        slot.appendChild(delBtn);

        wrap.appendChild(slot);
    }
}

// the Stats panel (design 4.3): localStorage's personal numbers against
// the story's totals, rendered on open like Extras
function renderStats() {
    const meta = loadMeta();
    const endings = (storyData && storyData.meta && storyData.meta.endings) || [];
    const badges = (config && config.achievements) || {};
    const gates = (config && config.unlocks) || {};
    const nodes = storyData ? Object.keys(storyData.nodes).length : 0;
    const saves = Object.keys(readStore(SAVES_KEY, {}));
    const rows = [
        ["Play time", formatPlayed(meta.playtime)],
        [
            "Endings",
            `${endings.filter(e => meta.endings.includes(e.id)).length}/${endings.length}`,
        ],
        [
            "Achievements",
            `${Object.keys(badges).filter(id => meta.achievements.includes(id)).length}/${
                Object.keys(badges).length
            }`,
        ],
        [
            "Unlocks",
            `${Object.keys(gates).filter(id => id in (meta.unlocks || {})).length}/${
                Object.keys(gates).length
            }`,
        ],
        ["Nodes read", `${(meta.read || []).length}/${nodes}`],
        ["Saves written", String(saves.length)],
    ];
    const list = document.getElementById("stats-list");
    list.textContent = "";
    for (const [name, value] of rows) {
        const li = document.createElement("li");
        const label = document.createElement("span");
        label.className = "stat-label";
        label.textContent = name;
        const amount = document.createElement("span");
        amount.className = "stat-value";
        amount.textContent = value;
        li.append(label, amount);
        list.appendChild(li);
    }
}

function updateBackButton() {
    document.getElementById("btn-back").disabled = !currentState || currentState.path.length <= 1;
    updateToolbarRelevance();
}

// context-aware toolbar (4.25): every control except Save and Settings
// parks in the ⋯ menu, disabled, while its rule is false and moves into
// the bar, enabled, the moment the rule turns true; re-evaluated on every
// state move and title transition
const toolbarRules = [
    ["btn-state", () => inRun() && currentState && (Object.keys(currentState.mood || {}).length > 0 || Object.keys(currentState.relationship || {}).length > 0)],
    ["btn-back", () => inRun() && currentState && currentState.path.length > 1],
    ["btn-rollback", () => inRun() && storyHistory.length >= 2],
    ["btn-history", () => inRun() && storyHistory.length > 0],
    ["btn-skip", () => inRun() && storyHistory.length > 0],
    // the title bar keeps Stats whenever the story tracks any (4.22)
    ["btn-stats", () => storyTracksStats()],
    ["btn-threads", () => inRun() && currentState && currentState.path.length > 0 && storyHasThreads(), true],
    ["btn-journal", () => inRun() && currentState && currentState.path.length > 0 &&
        storyHasJournal() && journalEntries.length > 0, true],
    ["btn-share", () => inRun() && currentState && currentState.path.length > 0, true],
    ["btn-title", () => inRun() && currentState && currentState.path.length > 0 &&
        (!config || config.titleButton !== false), true],
];

function inRun() {
    return !document.body.classList.contains("on-title");
}

function storyTracksStats() {
    if (!config) return false;
    return Boolean(
        (config.hud && config.hud.length) ||
        (config.achievements && Object.keys(config.achievements).length) ||
        (config.unlocks && Object.keys(config.unlocks).length)
    );
}

// static once story.json loads, so scan once and keep the answer; an
// early call before the fetch simply does not cache
let storyThreads = null;
function storyHasThreads() {
    if (storyThreads === null && storyData) {
        const hit = o => {
            if (!o || typeof o !== "object") return false;
            if (Array.isArray(o)) return o.some(hit);
            if (typeof o.op === "string" && o.op.startsWith("thread_")) return true;
            if (typeof o.type === "string" && o.type.startsWith("thread")) return true;
            return Object.values(o).some(hit);
        };
        storyThreads = hit(storyData.nodes);
    }
    return storyThreads === true;
}

// the same scan shape over the lines a journal marker rides (4.26)
let storyJournal = null;
function storyHasJournal() {
    if (storyJournal === null && storyData) {
        storyJournal = Object.values(storyData.nodes).some(node =>
            (node.variants || []).some(variant =>
                (variant.lines || []).some(entry =>
                    Array.isArray(entry) && entry.some(token => token.t === "mk" && token.k === "journal")
                )
            )
        );
    }
    return storyJournal === true;
}

// the bar reads in one canonical order and shows only what can act (4.32);
// every pass parks what cannot act in the ⋯ menu hidden, promotes what can
// into its own slot, and hides the ⋯ toggle when its menu would show nothing
const CANONICAL_BAR = [
    "btn-back", "btn-rollback", "btn-history", "btn-skip",
    "btn-stats", "btn-state", "btn-save", "btn-settings", "more-wrap",
];

function updateToolbarRelevance() {
    const nav = document.getElementById("toolbar");
    const menu = document.getElementById("more-menu");
    // a third element marks the permanent four: they live in the ⋯ menu
    // for good, hidden while irrelevant, and never promote (4.32)
    for (const [id, rule, neverPromote] of toolbarRules) {
        const btn = document.getElementById(id);
        if (!btn) continue;
        const relevant = rule();
        btn.disabled = !relevant;
        const want = neverPromote ? menu : relevant ? nav : menu;
        if (btn.parentElement !== want) want.appendChild(btn);
        // a parked button hides rather than sits disabled, so an empty menu
        // cannot sit behind a visible ⋯ (4.32)
        btn.hidden = btn.parentElement === menu && !relevant;
    }
    // canonical order re-asserted every pass: a mover returning from the
    // menu lands in its own slot rather than wherever it dropped (4.32)
    for (const id of CANONICAL_BAR) {
        const btn = document.getElementById(id);
        if (btn && btn.parentElement === nav) nav.appendChild(btn);
    }
    // Save never parks; on the title it shows only when a run exists to
    // save (4.25)
    const save = document.getElementById("btn-save");
    if (save) {
        save.hidden = document.body.classList.contains("on-title") &&
            !(currentState && currentState.path.length);
    }
    // ⋯ hides whenever its menu would show nothing - on the title always,
    // early in a run the same (4.32)
    const wrap = document.getElementById("more-wrap");
    if (wrap) wrap.hidden = [...menu.children].every(child => child.hidden);
}

function closeAllPanels() {
    for (const panel of document.querySelectorAll(".panel")) panel.hidden = true;
    for (const btn of document.querySelectorAll("[aria-controls]")) btn.setAttribute("aria-expanded", "false");
    resumeCountdown(); // no panel holds the clock any more (design 4.5)
}

// ---- title screen -------------------------------------------------------
const titleScreen = document.getElementById("title-screen");

function showTitle(parked = false) {
    titleScreen.hidden = false;
    // the bar only keeps what can act without a run (4.22)
    document.body.classList.add("on-title");
    updateToolbarRelevance();
    refreshJumpLive();
    // a run parked behind the menu (4.5), a link's run held behind the
    // title (4.25) or a stored autosave all come back through Continue
    document.getElementById("title-continue").hidden =
        !(parked || (currentState && currentState.path.length) || readAutosave());
    pauseCountdown();
    updateRecap();
    renderExtras(); // the hidden Extras panel is ready before it opens
    renderHud(); // the title screen carries no bar (design 4.5)
    updateRollbackButton();
    document.getElementById("title-start").focus();
}

function hideTitle() {
    titleScreen.hidden = true;
    document.body.classList.remove("on-title");
    updateToolbarRelevance();
    refreshJumpLive();
    resumeCountdown(); // a parked clock picks up where the title paused it
}

function openPanel(btnId) {
    const btn = document.getElementById(btnId);
    const panel = document.getElementById(btn.getAttribute("aria-controls"));
    closeAllPanels();
    panel.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    if (panel.id === "history-panel") renderHistoryList(true); // opens at the current line
    if (panel.id === "threads-panel") renderThreadsList();
    if (panel.id === "journal-panel") renderJournalList();
    if (panel.id === "save-panel") renderSaveSlots();
    if (panel.id === "stats-panel") renderStats();
    if (panel.id === "extras-panel") renderExtras();
    pauseCountdown(); // an open panel holds the clock (design 4.5)
}

function initControls() {
    // panels and the story column offset themselves from the live toolbar
    // height, which changes when the buttons wrap on narrow screens
    const toolbar = document.getElementById("toolbar");
    const syncToolbar = () =>
        document.documentElement.style.setProperty("--toolbar-height", `${toolbar.offsetHeight}px`);
    new ResizeObserver(syncToolbar).observe(toolbar);
    syncToolbar();

    document.getElementById("btn-state")?.addEventListener("click", () => {
        const panel = document.getElementById("state-panel");
        if (statePanelKind && panel && !panel.hidden) {
            toggleStatePanel(statePanelKind); // same kind toggles closed
            return;
        }
        const kind = statePanelKind
            || (Object.keys(currentState?.mood || {})[0]
                ? `mood:${Object.keys(currentState.mood)[0]}`
                : Object.keys(currentState?.relationship || {})[0]
                  ? `rel:${Object.keys(currentState.relationship)[0]}`
                  : "mood:skye");
        toggleStatePanel(kind);
    });
    document.getElementById("state-panel-close")?.addEventListener("click", () => {
        statePanelKind = null;
        const panel = document.getElementById("state-panel");
        if (panel) panel.hidden = true;
    });

    const debugToggle = document.getElementById("set-debug");
    if (debugToggle) {
        debugToggle.checked = settings.debugView === true;
        debugToggle.addEventListener("change", () => {
            settings.debugView = debugToggle.checked;
            writeStore(SETTINGS_KEY, settings);
            if (settings.debugView) {
                initDebug(true);
                refreshDebug();
            } else if (debugPanel) {
                debugPanel.remove();
                debugPanel = null;
            }
        });
    }

    const toggles = [
        ["btn-extras", "extras-panel"],
        ["btn-history", "history-panel"],
        ["btn-threads", "threads-panel"],
        ["btn-journal", "journal-panel"],
        ["btn-save", "save-panel"],
        ["btn-stats", "stats-panel"],
        ["btn-settings", "settings-panel"],
        ["btn-more", "more-menu"], // the ⋯ overflow holding Threads and Share (4.22)
    ];

    for (const [btnId, panelId] of toggles) {
        const btn = document.getElementById(btnId);
        const panel = document.getElementById(panelId);
        btn.addEventListener("click", () => {
            const willOpen = panel.hidden;
            closeAllPanels();
            if (willOpen) openPanel(btnId);
        });
    }

    for (const btn of document.querySelectorAll(".panel-close")) {
        btn.addEventListener("click", closeAllPanels);
    }

    // history search (4.34): live, display-only; the clear button empties
    // the field the same way selecting the text and deleting it would
    const search = document.getElementById("history-search");
    const searchClear = document.getElementById("history-search-clear");
    const applySearch = () => {
        searchClear.hidden = !search.value;
        renderHistoryList(false);
    };
    search.addEventListener("input", applySearch);
    searchClear.addEventListener("click", () => {
        search.value = "";
        applySearch();
        search.focus();
    });

    document.addEventListener("keydown", e => {
        if (e.key === "Escape") { closeAllPanels(); closeModal(); closeKeysModal(); return; }

        // never hijack keys while a form control has focus
        if (e.target.closest("input, textarea, select")) return;

        // Alt alone toggles the choice key hints (4.35): session-only,
        // preventDefault'd so the browser's menu bar never steals it
        if (e.key === "Alt" && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.repeat) {
            e.preventDefault();
            document.body.classList.toggle("hints-on");
            refreshKeyHints();
            return;
        }

        // the shortcut overlay (4.35): ? from anywhere the story owns
        if (e.key === "?" && !e.ctrlKey && !e.metaKey && !e.altKey) {
            e.preventDefault();
            openKeysModal();
            return;
        }

        // quicksave / quickload (design 4.4): swallowed here so the browser's
        // own save dialog never opens
        if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key || "").toLowerCase() === "s") {
            e.preventDefault();
            if (e.shiftKey) loadQuicksave();
            else writeQuicksave();
            return;
        }

        // rollback one line (design 4.4 P12): swallowed so the browser's own
        // undo never fires over the story
        if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key || "").toLowerCase() === "z") {
            e.preventDefault();
            rollbackOne();
            return;
        }

        // arrow-key choice browsing (4.28): the ring walks the live choices
        // and wraps; with nothing to ring - no list, or one the reader is
        // not looking at - the arrows keep their native scroll
        if (/^Arrow(?:Up|Down|Left|Right)$/.test(e.key)) {
            const live = activeChoiceButtons();
            const watching =
                live.length &&
                document.getElementById("title-screen").hidden &&
                !document.querySelector(".panel:not([hidden]), .modal:not([hidden])");
            if (watching) {
                e.preventDefault();
                const forward = e.key === "ArrowDown" || e.key === "ArrowRight";
                const ringed = document.querySelector(".story-choice.browsing");
                const at = live.indexOf(ringed);
                const next =
                    at === -1
                        ? live[forward ? 0 : live.length - 1]
                        : live[(at + (forward ? 1 : live.length - 1)) % live.length];
                if (ringed) ringed.classList.remove("browsing");
                next.classList.add("browsing");
                // the ring is focus, so the outline and the announcement
                // come from the browser itself (4.28)
                next.focus();
            }
            return;
        }

        // Space / Enter: a ringed or tab-focused choice takes the key itself,
        // preventDefault'd so the browser's own activation cannot fire it
        // twice; otherwise finish the reveal or follow the lone choice. When
        // another control has focus, let its native activation handle the key
        if (e.key === " " || e.key === "Enter") {
            const live = activeChoiceButtons();
            const ringed = document.querySelector(".story-choice.browsing");
            const focus = document.activeElement;
            const loose = !focus || focus === document.body;
            const meant = live.includes(focus)
                ? focus
                : loose && live.includes(ringed)
                  ? ringed
                  : null;
            if (meant) {
                e.preventDefault();
                meant.click();
                return;
            }
            if (e.target.closest("button, a")) return;
            e.preventDefault();
            advanceOrReveal();
            return;
        }

        // 1-9 picks that numbered choice
        if (/^[1-9]$/.test(e.key)) {
            const choices = activeChoiceButtons();
            const picked = choices[Number(e.key) - 1];
            if (picked) {
                e.preventDefault();
                picked.click();
            }
        }
    });

    // click anywhere that is not a control: finish the reveal, or follow the
    // lone choice (a branching point still needs an explicit pick)
    document.addEventListener("click", e => {
        if (e.target.closest("button, a, input, textarea, select, .panel, #toolbar, #title-screen")) return;
        advanceOrReveal();
    });

    document.getElementById("btn-back").addEventListener("click", () => window.history.back());
    document.getElementById("btn-rollback").addEventListener("click", () => rollbackOne());
    document.getElementById("btn-skip").addEventListener("click", () => {
        if (skipMode) {
            skipMode = false; // second press cancels the skip
            return;
        }
        triggerSkip();
    });
    document.getElementById("btn-share").addEventListener("click", sharePermalink);
    // author's Title button (design 4.5): default on, a string relabels,
    // false leaves it off the bar
    const titleBtn = document.getElementById("btn-title");
    if (config.titleButton === false) titleBtn.hidden = true;
    else if (typeof config.titleButton === "string") titleBtn.textContent = config.titleButton;
    titleBtn.addEventListener("click", () => {
        closeAllPanels();
        cancelAutoAdvance(); // reader input wins over the auto-follow
        showTitle(true); // no state moves: the run parks behind the menu
    });
    document.getElementById("title-continue").addEventListener("click", async () => {
        // a parked run just closes the menu; a link's run that has not
        // drawn yet replays now (4.25); a fresh visit restores the
        // autosave through the same path a save slot uses (design 4.4)
        if (!currentState.path.length) {
            const saved = readAutosave();
            if (saved) {
                restoreState(sanitizeState(saved)).then(refreshHistoryList).then(refreshThreadsList).then(refreshJournalList);
                return;
            }
            hideTitle();
            return;
        }
        if (!storyContainer.childElementCount) {
            // a shared link onto one node is a fresh read: it paces like a
            // live draw; a longer path is history and draws instantly (4.21).
            // The menu drops first: a block that parks mid-render (design
            // 1.3) would hold the title screen up over the running story
            hideTitle();
            await renderForward(0, true);
            return;
        }
        hideTitle(); // back onto the parked line; its clock resumes
    });
    // reset progression (4.25): restart and reset settings apply straight
    // away, the four irreversible ones ask in the modal first
    const RESETS = {
        restart: { direct: () => { closeAllPanels(); hideTitle(); resetStory(); } },
        settings: {
            direct: () => {
                removeStore(SETTINGS_KEY);
                window.location.reload(); // every reader setting back to default
            },
        },
        achievements: {
            label: "Remove achievements",
            text: "Clears every achievement and unlock you have earned. Endings, playtime, saves and settings stay.",
            run: () => {
                const meta = loadMeta();
                meta.achievements = [];
                meta.unlocks = {};
                writeStore(META_KEY, meta);
                metaCache = meta;
                renderExtras();
            },
        },
        saves: {
            label: "Clear saves",
            text: "Deletes every manual save slot and the autosave. Meta and settings stay.",
            run: () => {
                removeStore(SAVES_KEY);
                removeStore(AUTOSAVE_KEY);
            },
        },
        stats: {
            label: "Clear personal stats",
            text: "Deletes your endings, playtime, read nodes and recap. Saves and settings stay.",
            run: () => {
                removeStore(META_KEY);
                metaCache = null;
                pendingUnlocks = [];
                renderExtras();
                renderStats();
            },
        },
        cache: {
            label: "Clear cache",
            text: "Deletes everything this site stored in your browser and returns to the title screen.",
            run: () => {
                const keys = [];
                for (let i = 0; i < localStorage.length; i++) {
                    const key = localStorage.key(i);
                    if (key && key.startsWith("vn-template.")) keys.push(key);
                }
                for (const key of keys) removeStore(key);
                window.location.reload();
            },
        },
    };

    const modal = document.getElementById("confirm-modal");
    let pendingReset = null;

    function closeModal() {
        modal.hidden = true;
        pendingReset = null;
    }

    // the reset grid (4.25 amended): each button runs its own entry, the
    // four irreversible ones through the confirm modal first
    function runReset(key) {
        const entry = RESETS[key];
        if (!entry) return;
        if (entry.direct) {
            entry.direct();
            return;
        }
        pendingReset = entry;
        document.getElementById("confirm-title").textContent = entry.label;
        document.getElementById("confirm-text").textContent = entry.text;
        document.getElementById("confirm-ok").textContent = entry.label;
        modal.hidden = false;
        document.getElementById("confirm-cancel").focus();
    }

    for (const button of document.querySelectorAll("[data-reset]")) {
        button.addEventListener("click", () => runReset(button.dataset.reset));
    }
    document.getElementById("confirm-cancel").addEventListener("click", closeModal);
    modal.addEventListener("click", e => {
        if (e.target === modal) closeModal(); // the backdrop counts as Cancel
    });

    // the shortcut overlay (4.35): Settings opens it for readers who
    // never guess keys, ? and Esc are wired in the key handler above
    document.getElementById("set-keys").addEventListener("click", openKeysModal);
    document.getElementById("keys-close").addEventListener("click", closeKeysModal);
    document.getElementById("keys-modal").addEventListener("click", e => {
        if (e.target === e.currentTarget) closeKeysModal(); // backdrop counts as close
    });
    document.getElementById("confirm-ok").addEventListener("click", () => {
        const entry = pendingReset;
        closeModal();
        if (entry) entry.run();
    });

    // title screen
    document.getElementById("title-heading").textContent = document.title;
    document.getElementById("title-start").addEventListener("click", () => {
        hideTitle();
        resetStory();
    });
    document.getElementById("title-load").addEventListener("click", () => openPanel("btn-save"));
    document.getElementById("title-settings").addEventListener("click", () => openPanel("btn-settings"));
    document.getElementById("title-extras").addEventListener("click", () => openPanel("title-extras"));

    // settings
    const speedInput = document.getElementById("set-text-speed");
    const speedOut = document.getElementById("set-text-speed-out");
    speedInput.value = settings.textSpeed ?? config.textSpeed;
    speedOut.textContent = `${speedInput.value}ms/char`;
    speedInput.addEventListener("input", () => {
        settings.textSpeed = Number(speedInput.value);
        config.textSpeed = settings.textSpeed;
        speedOut.textContent = `${speedInput.value}ms/char`;
        writeStore(SETTINGS_KEY, settings);
    });

    const fontInput = document.getElementById("set-font-size");
    const fontOut = document.getElementById("set-font-size-out");
    fontInput.value = settings.fontSize;
    fontOut.textContent = `${settings.fontSize}%`;
    fontInput.addEventListener("input", () => {
        settings.fontSize = Number(fontInput.value);
        fontOut.textContent = `${settings.fontSize}%`;
        applyFontScale(); // design 4.6: the prose resizes as it is dragged
        writeStore(SETTINGS_KEY, settings);
    });

    const motionInput = document.getElementById("set-reduced-motion");
    motionInput.checked = settings.reduceMotion;
    motionInput.addEventListener("change", () => {
        settings.reduceMotion = motionInput.checked;
        writeStore(SETTINGS_KEY, settings);
    });

    const contrastInput = document.getElementById("set-high-contrast");
    contrastInput.checked = settings.highContrast;
    contrastInput.addEventListener("change", () => {
        settings.highContrast = contrastInput.checked;
        document.body.classList.toggle("high-contrast", settings.highContrast);
        writeStore(SETTINGS_KEY, settings);
    });

    const volumeInput = document.getElementById("set-volume");
    const volumeOut = document.getElementById("set-volume-out");
    volumeInput.value = Math.round(settings.volume * 100);
    volumeOut.textContent = `${volumeInput.value}%`;
    volumeInput.addEventListener("input", () => {
        settings.volume = Number(volumeInput.value) / 100;
        volumeOut.textContent = `${volumeInput.value}%`;
        if (!settings.muted) {
            for (const track of [...bgmTracks, ...ambTracks]) track.volume = settings.volume;
        }
        writeStore(SETTINGS_KEY, settings);
    });

    const muteInput = document.getElementById("set-mute");
    muteInput.checked = settings.muted;
    muteInput.addEventListener("change", () => {
        settings.muted = muteInput.checked;
        for (const track of [...bgmTracks, ...ambTracks]) track.volume = musicVolume();
        writeStore(SETTINGS_KEY, settings);
    });

    const autoReadInput = document.getElementById("set-auto-read");
    autoReadInput.checked = settings.autoRead;
    autoReadInput.addEventListener("change", () => {
        settings.autoRead = autoReadInput.checked;
        writeStore(SETTINGS_KEY, settings);
        // a line already waiting for a click starts the beat from there (4.22)
        if (settings.autoRead) wakeLineParks();
    });

    const timedInput = document.getElementById("set-timed-choices");
    timedInput.checked = settings.timedChoices;
    timedInput.addEventListener("change", () => {
        settings.timedChoices = timedInput.checked;
        writeStore(SETTINGS_KEY, settings);
        // the kill-switch cancels a clock already running (design 4.5)
        if (!settings.timedChoices) cancelCountdown();
    });

    // choice layout (design 4.22): two body classes, one loop guard
    const compactInput = document.getElementById("set-compact-choices");
    compactInput.checked = settings.compactChoices;
    compactInput.addEventListener("change", () => {
        settings.compactChoices = compactInput.checked;
        document.body.classList.toggle("compact-choices", settings.compactChoices);
        writeStore(SETTINGS_KEY, settings);
    });

    const wideInput = document.getElementById("set-wide-choices");
    wideInput.checked = settings.wideChoices;
    wideInput.addEventListener("change", () => {
        settings.wideChoices = wideInput.checked;
        document.body.classList.toggle("wide-choices", settings.wideChoices);
        writeStore(SETTINGS_KEY, settings);
    });

    // the settings bench (4.32): every override defaults to null = follow
    // the story's config, and an explicit choice persists like the rest
    const presentationSelect = document.getElementById("set-presentation");
    presentationSelect.value = settings.presentation || "";
    presentationSelect.addEventListener("change", () => {
        settings.presentation = presentationSelect.value || null;
        writeStore(SETTINGS_KEY, settings);
        // the live page flips at once; the next node re-reads the rule anyway
        const path = currentState && currentState.path;
        const node = path && path.length ? storyData.nodes[path[path.length - 1]] : null;
        setPresentation(nodePresentation(node));
    });

    const typewriterInput = document.getElementById("set-typewriter");
    typewriterInput.checked = settings.typewriter ?? config.typewriter !== false;
    typewriterInput.addEventListener("change", () => {
        settings.typewriter = typewriterInput.checked;
        writeStore(SETTINGS_KEY, settings);
    });

    const autosaveInput = document.getElementById("set-autosave");
    autosaveInput.checked = settings.autosave ?? config.autosave !== false;
    autosaveInput.addEventListener("change", () => {
        settings.autosave = autosaveInput.checked;
        writeStore(SETTINGS_KEY, settings);
    });

    const chapterInput = document.getElementById("set-chapter-announcements");
    chapterInput.checked = settings.chapterAnnouncements;
    chapterInput.addEventListener("change", () => {
        settings.chapterAnnouncements = chapterInput.checked;
        writeStore(SETTINGS_KEY, settings);
    });

    const transitionInput = document.getElementById("set-transition-speed");
    const transitionOut = document.getElementById("set-transition-speed-out");
    transitionInput.value = settings.transitionSpeed ?? 100;
    transitionOut.textContent = `${transitionInput.value}%`;
    transitionInput.addEventListener("input", () => {
        settings.transitionSpeed = Number(transitionInput.value);
        transitionOut.textContent = `${transitionInput.value}%`;
        writeStore(SETTINGS_KEY, settings);
        applySettings(); // entrance duration and weather fades follow at once
    });

    const blipInput = document.getElementById("set-blip-volume");
    const blipOut = document.getElementById("set-blip-volume-out");
    blipInput.value = settings.blipVolume;
    blipOut.textContent = `${blipInput.value}%`;
    blipInput.addEventListener("input", () => {
        settings.blipVolume = Number(blipInput.value);
        blipOut.textContent = `${blipInput.value}%`;
        writeStore(SETTINGS_KEY, settings);
    });

    const accentInput = document.getElementById("set-accent-colour");
    accentInput.value = settings.accentColour || config.accentColour || "#c4b5fd";
    accentInput.addEventListener("input", () => {
        settings.accentColour = accentInput.value;
        writeStore(SETTINGS_KEY, settings);
        applyTheme(); // --accent and the luminance rule follow at once (4.33)
    });

    const storyFontSelect = document.getElementById("set-story-font");
    storyFontSelect.value = settings.storyFont || "";
    storyFontSelect.addEventListener("change", () => {
        settings.storyFont = storyFontSelect.value || null;
        writeStore(SETTINGS_KEY, settings);
        applyTheme();
    });

    // design 4.9: the row exists only for a story that ships translations
    const langRow = document.getElementById("set-lang-row");
    const langSelect = document.getElementById("set-lang");
    const langs = shippedLangs();
    if (langRow && langSelect) {
        langRow.hidden = !langs.length;
        if (langs.length) {
            langSelect.replaceChildren();
            const original = document.createElement("option");
            original.value = "";
            original.textContent = "Original";
            langSelect.appendChild(original);
            for (const code of langs) {
                const option = document.createElement("option");
                option.value = code;
                option.textContent = langName(code);
                langSelect.appendChild(option);
            }
            langSelect.value = lang || "";
            langSelect.addEventListener("change", () => setLang(langSelect.value));
        }
    }
}

const settings = {
    textSpeed: null,
    reduceMotion: false,
    highContrast: false,
    volume: 0.5, // 50% (design 4.25)
    muted: false,
    autoRead: true, // Auto reading mode on by default (design 4.25)
    timedChoices: true, // countdown kill-switch, on unless turned off (4.5)
    fontSize: 100, // story text as a percent of its base size (design 4.6)
    lang: null, // the reader's language choice, source language when null (4.9)
    compactChoices: false, // tighter choice blocks (design 4.22)
    wideChoices: false, // choices break out of the text column (4.22)
    // the settings bench (4.32): null follows the story's config everywhere
    presentation: null, // "book" | "textbox" | null auto (node, then config)
    typewriter: null, // null follows config.typewriter
    autosave: null, // null follows config.autosave
    chapterAnnouncements: true, // the 4.27 card, on until turned off
    transitionSpeed: null, // null = the story's configured timings (100)
    blipVolume: 100, // /voice blip scale under master volume and mute
    accentColour: null, // null follows theme.accentColour
    storyFont: null, // "sans" | "mono" | null follows theme.font
    debugView: false, // author debug overlay (the ?debug panel), off by default
};

// Start the rendering of the story plz
// ---- ?debug overlay (design 4.2) ------------------------------------------
// node/variant, the full state dump and every choice with the reason it is
// hidden; on only when the URL carries ?debug

let debugPanel = null;

function initDebug(force = false) {
    if (debugPanel) return;
    if (!force && !settings.debugView && !new URLSearchParams(window.location.search).has("debug")) return;
    debugPanel = document.createElement("pre");
    debugPanel.id = "debug-overlay";
    debugPanel.style.cssText =
        "position:fixed;right:8px;bottom:8px;max-width:46%;max-height:60%;overflow:auto;" +
        "margin:0;padding:8px 10px;background:rgba(0,0,0,.85);color:#9f9;" +
        "font:11px/1.45 monospace;z-index:99;pointer-events:none;white-space:pre-wrap;";
    document.body.appendChild(debugPanel);
}

// the first sub-expression that made a false cond false, as text
function condWhy(cond, state) {
    if (!cond || evalCond(cond, state)) return "";
    switch (cond.op) {
        case "truth": return cond.name;
        case "cmp": return `${JSON.stringify(cond.lhs)} ${cond.cmp} ${JSON.stringify(cond.rhs)}`;
        case "not": return `not (${condWhy(cond.arg, state) || "?"})`;
        case "and":
            return cond.args.map(arg => condWhy(arg, state)).filter(Boolean).join(" and ") || "and";
        case "or":
            return cond.args.map(arg => condWhy(arg, state)).filter(Boolean).join(" or ") || "or";
        case "count": return `count ${cond.min}..${cond.max}`;
        case "size": return `count(${cond.name})`;
        case "math": {
            const leaf = side => (side && typeof side === "object"
                ? condWhy(side, state) || "?"
                : String(side));
            return `${leaf(cond.lhs)} ${cond.fn} ${leaf(cond.rhs)}`;
        }
        case "meta_var": return `meta(${cond.name})`;
        case "visits": return `visits(${cond.id})`;
        case "mood_near": return `${cond.char} is not near ${cond.emotion} (is ${classifyMood(cond.char, state).emotion})`;
        case "rel_near": return `${cond.a} towards ${cond.b} is not near ${cond.status} (is ${classifyRelationship(cond.a, cond.b, state).status})`;
        case "mood_axis": return `${cond.char}.${cond.axis}`;
        case "rel_axis": return `${cond.a}.${cond.b}.${cond.axis}`;
        case "thread":
        case "thread_open": return `thread(${cond.id})`;
        case "thread_done": return `thread_done(${cond.id})`;
        default: return "condition";
    }
}

// why one choice is hidden; null = visible (mirrors visibleChoices' order)
function choiceFailure(state, node, choice, choiceIndex) {
    if (liveNext(state, node)) return "suppressed by next";
    const index = state.path.length - 1;
    const nodeId = state.path[index];
    const variantIndex = variantIndexFor(state, node, index);
    if (choice.once && state.used.includes(choiceUsedKey(nodeId, variantIndex, choiceIndex, choice))) {
        return "once: already used";
    }
    if (choice.if) {
        const why = condWhy(choice.if, state);
        if (why) return `if: ${why}`;
    }
    if (!chanceOffered(state, nodeId, choiceIndex, choice.chance)) {
        return `chance ${choice.chance}: rolled against`;
    }
    const target = storyData.nodes[choice.to];
    if (target && state.path.slice(0, index + 1).includes(choice.to)) {
        if (choice.menu) return "menu: already read";
        if (!target.revisit) return "revisit: already visited";
    }
    return null;
}

function refreshDebug() {
    if (!debugPanel) return;
    const state = currentState || emptyState();
    const nodeId = state.path[state.path.length - 1];
    const node = nodeId ? storyData.nodes[nodeId] : null;
    const lines = [];
    const variantIndex = state.variants[state.variants.length - 1];
    lines.push(`node: ${nodeId ?? "-"}${node ? ` (variant ${variantIndex ?? "-"})` : ""}`);
    lines.push(`path: ${state.path.join(" > ") || "-"}`);
    lines.push(`vars: ${JSON.stringify(state.vars)}`);
    lines.push(`visits: ${JSON.stringify(state.visits)}`);
    lines.push(`used: ${JSON.stringify(state.used)}`);
    lines.push(`rng: seed ${state.rng.seed} n ${state.rng.n}`);
    if (node) {
        const variant = nodeVariant(node, variantIndex);
        lines.push("choices:");
        const lockedSet = new Set(
            lockedChoices(state, node, variant, state.path, state.path.length - 1),
        );
        (variant.choices || []).forEach((choice, i) => {
            if (choice.heading) return; // section header, nothing to gate (4.19)
            const failure = choiceFailure(state, node, choice, i);
            const locked = !failure && lockedSet.has(choice) ? choice.lock : null;
            const flags = [
                choice.once ? "once" : "",
                choice.chance !== undefined && choice.chance < 100 ? `chance ${choice.chance}` : "",
                choice.fallback ? "fallback" : "",
            ].filter(Boolean).join(",");
            lines.push(
                `  ${failure ? "[x]" : locked ? "[~]" : "[ ]"} ${choice.label} -> ${choice.to}` +
                `${flags ? ` (${flags})` : ""}` +
                `${failure ? `  ${failure}` : locked ? `  locked: ${t(locked, state.vars)}` : ""}`,
            );
        });
    }
    debugPanel.textContent = lines.join("\n");
}

async function initStory() {
    showStatus("Loading story…");
    try {
        await loadConfig();
        applyTheme();
        await loadColours();

        document.body.style.background = config.backgroundColour || "#111";
        storyContainer.style.color = config.textColour || "#eee";

        // layout settings live in css, but their values come from the config
        if (config.maxTextWidth) {
            document.documentElement.style.setProperty("--max-text-width", `${config.maxTextWidth}px`);
        }
        if (config.scenePadding) {
            document.documentElement.style.setProperty("--scene-padding", config.scenePadding);
        }

        const res = await fetch("story.json");
        if (!res.ok) {
            throw new Error(`story.json returned ${res.status} - run python3 tools/generate_story.py first`);
        }
        storyData = await res.json();
        if (storyData.version !== 2 || !storyData.nodes) {
            throw new Error("story.json is not version 2 - run python3 tools/generate_story.py first");
        }

        const state = loadStateFromURL();
        const bootParams = new URLSearchParams(window.location.search);
        const embedMode = bootParams.get("embed") === "1";
        const launchMode = bootParams.get("autostart") === "1" || embedMode;
        initDebug();

        loadSettings();
        lang = pickLanguage(); // design 4.9: ?lang= over the stored choice
        applySettings();
        initControls();

        hideStatus();
        if (state.path.length) {
            // a shared link or a reload: rebuild every step's state exactly,
            // but hold the draw behind Continue - every visit lands on the
            // title screen and the link waits there (4.25)
            stepStates = computeStepStates(state);
            currentState = stepStates[stepStates.length - 1] || state;
            if (launchMode && stepStates.length) {
                applyLaunchOverrides(currentState, state);
            }
        } else {
            currentState = emptyState();
        }
        showTitle();
        updateBackButton();
        refreshDebug();
        // testing hook (design 4.2): park the open Extras panel for a
        // headless gallery screenshot
        if (new URLSearchParams(window.location.search).get("extras") === "1") {
            openPanel("title-extras");
        }
        // testing hook (design 4.3): park the Stats panel for a headless
        // dump of the personal counts
        if (new URLSearchParams(window.location.search).get("stats") === "1") {
            openPanel("btn-stats");
        }
        // the journal's own dump hook (design 4.26), the ?stats=1 shape
        if (new URLSearchParams(window.location.search).get("journal") === "1") {
            openPanel("btn-journal");
        }
        // author testing hooks: ?statepanel=mood:skye opens that HUD
        // aside; ?autostart=1 skips the title screen (screenshot passes)
        if (embedMode) {
            document.body.classList.add("embed");
            document.documentElement.classList.add("embed");
        }
        if (launchMode && state.path.length) {
            // launch links (4.40): a ?state= blob with autostart resumes the
            // parked run directly instead of resetting the story
            hideTitle();
            await renderForward(0, true);
            refreshHistoryList();
            refreshThreadsList();
            refreshJournalList();
        } else if (bootParams.get("autostart") === "1") {
            document.getElementById("title-start")?.click();
        }
        if (bootParams.get("statepanel")) {
            toggleStatePanel(bootParams.get("statepanel"));
        }
        if (bootParams.get("wide") === "1") {
            settings.wideChoices = true;
            writeStore(SETTINGS_KEY, settings);
            applySettings();
        }
        // author testing hook: ?advance=N clicks through N lines/choices
        // on a timer, so headless screenshots can reach mid-chapter states
        const advParam = parseInt(bootParams.get("advance") || "", 10);
        if (Number.isFinite(advParam) && advParam > 0) {
            let left = advParam;
            const iv = setInterval(() => {
                if (left-- <= 0) {
                    clearInterval(iv);
                    return;
                }
                const btns = document.querySelectorAll(".story-choice.active:not(:disabled)");
                if (btns.length) btns[0].click();
                else advanceOrReveal();
            }, 400);
        }
    } catch (e) {
        console.error(e);
        showStatus(`Could not start the story: ${e.message}`, () => window.location.reload());
    }
}

initStory();
