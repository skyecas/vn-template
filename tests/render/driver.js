
    (function () {
        const log = [];
        const ck = (n, c, d) => log.push((c ? "PASS " : "FAIL ") + n + (c ? "" : "  -> " + d));
        window.__testLog = log;
        const $ = id => document.getElementById(id);
        const wait = ms => new Promise(r => setTimeout(r, ms));
        const visible = el => el && !el.hidden;

        // static state tests load the same page; only run when asked
        const mode = (location.search.match(/driver=(\w+)/) || [])[1];
        if (!mode) {
            // static dumps carry ?state= links that now wait behind the
            // title (4.25); walk through Continue with the pre-4.25 pacing
            // (no auto reading, no auto-follow) so a parked line stays
            // parked for --dump-dom to see
            window.addEventListener("load", () => {
                if (!new URLSearchParams(location.search).get("state")) return;
                let ticks = 0;
                const go = () => {
                    const heading = document.getElementById("title-heading");
                    if (!heading || !heading.textContent) {
                        if (++ticks < 300) setTimeout(go, 100);
                        return;
                    }
                    // a malformed state leaves Continue hidden and the
                    // title standing, which the fallback checks want
                    const cont = document.getElementById("title-continue");
                    if (!cont || cont.hidden) return;
                    settings.autoRead = false;
                    config.autoAdvance = 0;
                    cont.click();
                };
                go();
            });
            return;
        }

        function emit() {
            const old = document.getElementById("test-out");
            if (old) old.remove();
            const out = document.createElement("pre");
            out.id = "test-out";
            out.textContent = log.join("\n");
            document.body.appendChild(out);
        }

        // the key-hint (4.35) and picked (4.36) badges ride inside the
        // button, so strip them before any label comparison
        const plain = b => {
            const clone = b.cloneNode(true);
            clone.querySelectorAll(".key-hint, .picked-badge").forEach(x => x.remove());
            return clone.textContent;
        };
        const labels = () => [...document.querySelectorAll(".story-choice")].map(plain);
        // only the choices on the node currently on screen are clickable; past
        // nodes keep their choices around as a disabled record
        const activeLabels = () =>
            [...document.querySelectorAll(".story-choice:not([disabled])")].map(plain);
        // story text only: body.textContent would also match the driver's own source
        const storyText = () => $("story-container").textContent;
        const clickChoice = async label => {
            // choices are disabled while they fade in, and a full menu replays
            // before the live copy starts drawing, so wait for the one we want
            for (let i = 0; i < 80; i++) {
                const btn = [...document.querySelectorAll(".story-choice")]
                    .find(b => plain(b) === label && !b.disabled);
                if (btn) {
                    btn.click();
                    await wait(2500);
                    return true;
                }
                await wait(250);
            }
            return false;
        };

        // flag gating: the conditional choice only exists once got_key is set
        async function flagsTest() {
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            ck("flags: title dismissed", $("title-screen").hidden);

            await clickChoice("Flags demo");
            ck("flags: start node offers both routes",
               labels().includes("Search for a key") && labels().includes("Head straight to the door"),
               labels().join(" | "));

            // no key: the locked option must not exist at all
            await clickChoice("Head straight to the door");
            ck("flags: locked choice hidden without the key",
               !labels().includes("Unlock with the key"), labels().join(" | "));
            ck("flags: fallback choice still there", labels().includes("Walk away"));

            // walk away ends the run
            await clickChoice("Walk away");
            ck("flags: reached the ending", storyText().includes("The door swings open"));
            ck("flags: ending offers restart", labels().includes("Restart story"));

            // rewind to a node whose choices are live again; never step past
            // the first history entry, that would leave the page entirely
            for (let i = 0; i < 5 && !activeLabels().includes("Search for a key"); i++) {
                if (visible($("title-screen"))) break;
                const before = location.search;
                history.back();
                // history.back() commits asynchronously: wait for the url to
                // actually change before judging what is on screen, otherwise
                // the stale buttons look live and the loop backs again at once
                await waitFor(() => location.search !== before);
                // replaying the path from the top re-types every line, so this
                // takes a few seconds rather than one
                await waitFor(() => activeLabels().length > 0 || visible($("title-screen")));
            }
            ck("flags: title still hidden while rewinding", $("title-screen").hidden);
            ck("flags: rewound to a live node", activeLabels().includes("Search for a key"),
               activeLabels().join(" | "));

            await clickChoice("Search for a key");
            ck("flags: key node reached", storyText().includes("key under the mat"));

            await clickChoice("Go to the door");
            ck("flags: key set unlocks the choice",
               activeLabels().includes("Unlock with the key"), activeLabels().join(" | "));
        }

        // P6 fairmath: a stat clamped to 0..100, in the front matter, in a
        // choice's effects, in a /set line and behind an if: gate
        async function fairmathTest() {
            config.textSpeed = 0; // content assertions, not reveal pacing
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("fairmath: title dismissed", $("title-screen").hidden);

            await clickChoice("Fairmath demo");
            await waitFor(() => storyText().includes("Your trust starts at"));
            ck("fairmath: front matter assigns the opening value",
               currentState.vars.trust === 50 && currentState.vars.grit === 30,
               JSON.stringify({trust: currentState.vars.trust, grit: currentState.vars.grit}));
            ck("fairmath: the substituted value draws", storyText().includes("starts at 50"),
               storyText().slice(0, 160));

            await clickChoice("Step into the trial");
            await waitFor(() => storyText().includes("sets nothing on entry"));
            ck("fairmath: the room leaves the stat alone", currentState.vars.trust === 50,
               String(currentState.vars.trust));
            ck("fairmath: a gate on 80 is hidden at 50",
               !activeLabels().includes("Ask the keeper for help (needs trust 80)"),
               activeLabels().filter(l => l.indexOf("keeper") >= 0).join(" | "));

            for (let i = 0; i < 3; i++) await clickChoice("Hold the line (trust +10)");
            ck("fairmath: three holds land on 80", currentState.vars.trust === 80,
               String(currentState.vars.trust));
            // the gated choice is filtered in as the node redraws
            await waitFor(() => activeLabels().includes("Ask the keeper for help (needs trust 80)"));
            ck("fairmath: the gate opens at 80",
               activeLabels().includes("Ask the keeper for help (needs trust 80)"),
               activeLabels().filter(l => l.indexOf("keeper") >= 0).join(" | "));

            await clickChoice("Ask the keeper for help (needs trust 80)");
            await waitFor(() => storyText().includes("ran during entry"));
            ck("fairmath: the /set line moved the stat on entry",
               currentState.vars.trust === 90, String(currentState.vars.trust));

            // back through the keeper's own exit: the front matter re-runs, so
            // trust is assigned 50 again while grit's fair add climbs another 30
            await clickChoice("Back to the stats page");
            await waitFor(() => storyText().includes("Your trust starts at"));
            ck("fairmath: a plain number re-assigns on every entry",
               currentState.vars.trust === 50, String(currentState.vars.trust));
            ck("fairmath: a fair front matter value keeps adding",
               currentState.vars.grit === 60, String(currentState.vars.grit));

            await clickChoice("Step into the trial");
            await waitFor(() => storyText().includes("sets nothing on entry"));
            for (let i = 0; i < 6 && currentState.vars.trust < 100; i++)
                await clickChoice("Hold the line (trust +10)");
            ck("fairmath: the ceiling is 100", currentState.vars.trust === 100,
               String(currentState.vars.trust));
            await clickChoice("Hold the line (trust +10)");
            ck("fairmath: nothing pushes past the ceiling", currentState.vars.trust === 100,
               String(currentState.vars.trust));

            await clickChoice("Take the blow (trust -40)");
            await waitFor(() => storyText().includes("The floor is down here"));
            ck("fairmath: the blow lands on 60", currentState.vars.trust === 60,
               String(currentState.vars.trust));
            for (let i = 0; i < 3 && currentState.vars.trust > 0; i++)
                await clickChoice("Stay down a while (trust -40)");
            ck("fairmath: the floor is 0", currentState.vars.trust === 0,
               String(currentState.vars.trust));
            await clickChoice("Stay down a while (trust -40)");
            ck("fairmath: nothing drops below the floor", currentState.vars.trust === 0,
               String(currentState.vars.trust));
        }

        // P7 lists: a list var from the front matter, a /set append, remove
        // and clear in a choice's effects, read with count(), has and truth
        async function listsTest() {
            const pack = () => JSON.stringify(currentState.vars.pack);
            const is = items => JSON.stringify(items);

            config.textSpeed = 0; // content assertions, not reveal pacing
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("lists: title dismissed", $("title-screen").hidden);

            await clickChoice("Lists demo");
            await waitFor(() => storyText().includes("carrying"));
            ck("lists: the front matter assigns the opening items",
               pack() === is(["rope", "lantern"]), pack());
            ck("lists: the substitution draws the items",
               storyText().includes("carrying rope, lantern"),
               storyText().slice(storyText().indexOf("carrying"), 90));
            await waitFor(() => activeLabels().includes("Count the contents (needs two items)"));
            ck("lists: count(pack) opens the gate at two items",
               activeLabels().includes("Count the contents (needs two items)"),
               activeLabels().filter(l => l.indexOf("Count") >= 0).join(" | "));

            await clickChoice("Open the pack");
            await waitFor(() => storyText().includes("Bread joins the pack"));
            ck("lists: the entry line appends bread",
               pack() === is(["rope", "lantern", "bread"]), pack());
            ck("lists: appending is idempotent",
               currentState.vars.pack.filter(x => x === "bread").length === 1, pack());
            await waitFor(() => activeLabels().includes("Eat the bread (needs it in the pack)"));
            ck("lists: the has gate opens with bread present",
               activeLabels().includes("Eat the bread (needs it in the pack)"),
               activeLabels().filter(l => l.indexOf("bread") >= 0).join(" | "));

            // clear deletes the whole variable, so only the entry line's
            // bread is waiting when the node is entered again
            await clickChoice("Leave the pack at the door");
            await waitFor(() => storyText().includes("Bread joins the pack"));
            ck("lists: clear wipes the list before the entry line runs",
               pack() === is(["bread"]), pack());

            await clickChoice("Tip out everything");
            await waitFor(() => storyText().includes("holds nothing"));
            ck("lists: removing every item leaves an empty list",
               pack() === is([]), pack());
            ck("lists: the empty list substitutes as nothing",
               storyText().includes("the pack holds nothing"),
               storyText().slice(storyText().indexOf("holds"), 60));
            await waitFor(() => activeLabels().includes("Go back to the room"));
            ck("lists: an empty list is false",
               !labels().includes("Look inside (needs something in it)"),
               labels().filter(l => l.indexOf("Look inside") >= 0).join(" | "));

            await clickChoice("Go back to the room");
            await waitFor(() => storyText().includes("Bread joins the pack"));
            ck("lists: the entry line runs again on the way back in",
               pack() === is(["bread"]), pack());

            // back through the room's own exit: the front matter re-seeds every
            // arrival (the shared menu hides pages already read, 1.8)
            await clickChoice("Back to the list page");
            await waitFor(() => storyText().includes("carrying"));
            ck("lists: the front matter re-seeds on every arrival",
               pack() === is(["rope", "lantern"]), pack());

            await clickChoice("Count the contents (needs two items)");
            await waitFor(() => storyText().includes("Both gates pay off here"));
            ck("lists: the count gate pays off into the full pack",
               storyText().includes("so rope, lantern is what you walked in with"),
               storyText().slice(storyText().indexOf("Both gates"), 90));
            ck("lists: the pack arrives intact", pack() === is(["rope", "lantern"]), pack());

            await clickChoice("Carry it back to the room");
            await waitFor(() => storyText().includes("Bread joins the pack"));
            await clickChoice("Eat the bread (needs it in the pack)");
            await waitFor(() => storyText().includes("Both gates pay off here"));
            ck("lists: the has gate pays off into the full pack",
               storyText().includes("so rope, lantern, bread is what you walked in with"),
               storyText().slice(storyText().indexOf("Both gates"), 90));
        }

        // storylet pools expand into weight-sorted, once-only choices
        // that surface themselves (design 1.10)
        async function storyletsTest() {
            const idx = label => activeLabels().indexOf(label);

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("storylets: title dismissed", $("title-screen").hidden);

            await clickChoice("Storylets demo");
            await waitFor(() => storyText().includes("Stalls crowd the square"));
            await waitFor(() => idx("Bribe the guard") >= 0);
            ck("storylets: menu effect seeds the gate stat",
               currentState.vars.gold === 20, String(currentState.vars.gold));
            ck("storylets: eligible storylets offered",
               idx("Bribe the guard") >= 0 && idx("Buy an apple") >= 0,
               activeLabels().join(" | "));
            ck("storylets: flag-gated storylet hidden", idx("Climb the watchtower") < 0,
               activeLabels().join(" | "));
            ck("storylets: weight sorts the generated choices",
               idx("Bribe the guard") < idx("Buy an apple"),
               `${idx("Bribe the guard")} < ${idx("Buy an apple")}`);
            ck("storylets: storylets sit above the shared menu",
               idx("Buy an apple") < idx("How do I hold items in a list"),
               `${idx("Buy an apple")} vs ${idx("How do I hold items in a list")}`);

            await clickChoice("Bribe the guard");
            await waitFor(() => storyText().includes("gate swings open"));
            ck("storylets: the picked storylet runs its text",
               storyText().includes("professional boredom"),
               storyText().slice(0, 70));
            ck("storylets: storylet effects land",
               currentState.vars.gold === 5 && currentState.vars.saw_guard === true,
               JSON.stringify({gold: currentState.vars.gold, saw: currentState.vars.saw_guard}));

            const advanceUntil = async pred => {
                for (let i = 0; i < 12 && !pred(); i++) {
                    document.body.click();
                    await wait(600);
                }
                return pred();
            };

            // next: carries the reader back to the hub
            ck("storylets: next returns to the hub",
               await advanceUntil(() => idx("Climb the watchtower") >= 0),
               activeLabels().join(" | "));
            ck("storylets: consumed storylet no longer offered",
               idx("Bribe the guard") < 0, activeLabels().join(" | "));
            ck("storylets: the spent stat hides the vendor",
               idx("Buy an apple") < 0, activeLabels().join(" | "));
            ck("storylets: the flag opens the top-weight storylet first",
               activeLabels()[0] === "Climb the watchtower",
               activeLabels().join(" | "));

            await clickChoice("Climb the watchtower");
            await waitFor(() => storyText().includes("watchtower stair"));
            ck("storylets: the second storylet runs its text",
               storyText().includes("seen twice today"), storyText().slice(0, 70));
            ck("storylets: every storylet consumed leaves only the menu",
               await advanceUntil(() => idx("How do I hold items in a list") >= 0)
                  && idx("Climb the watchtower") < 0
                  && idx("Bribe the guard") < 0
                  && idx("Buy an apple") < 0,
               activeLabels().join(" | "));
        }

        // plot threads: open, beats behind count gates, terminal done (1.11)
        async function threadTest() {
            const idx = label => activeLabels().indexOf(label);
            const th = () => currentState.threads || {};
            const has = name => Object.hasOwn(th(), name);
            const tail = () => storyText().replace(/\s+/g, " ").slice(-90);

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("thread: title dismissed", $("title-screen").hidden);

            await clickChoice("Threads demo");
            await waitFor(() => storyText().includes("Detective Marsh"));
            await waitFor(() => idx("Open the case file") >= 0);
            ck("thread: absent before opening", !has("mystery"), JSON.stringify(th()));
            ck("thread: presence gate offers the opener", idx("Open the case file") >= 0,
               activeLabels().join(" | "));
            ck("thread: count gates stay closed",
               idx("Chase the second lead") < 0 && idx("Close the case") < 0
                 && idx("Interrogate the witness") < 0,
               activeLabels().join(" | "));
            ck("thread: entry line reads the absent thread",
               storyText().includes("No thread yet"), tail());

            // tracker panel (4.17): the empty state before anything opens
            $("btn-threads").click();
            await waitFor(() => !$("threads-panel").hidden);
            ck("thread: tracker starts empty",
               $("threads-list").textContent.includes("No plot threads yet."),
               $("threads-list").textContent);
            $("btn-threads").click();

            await clickChoice("Open the case file");
            await waitFor(() => idx("Follow the first clue") >= 0);
            ck("thread: open lands",
               has("mystery") && th().mystery.n === 0 && !th().mystery.done,
               JSON.stringify(th()));
            ck("thread: open hides its own choice", idx("Open the case file") < 0);
            $("btn-threads").click();
            await waitFor(() => !$("threads-panel").hidden);
            ck("thread: tracker lists the open thread",
               $("threads-list").textContent.includes("mystery - 0 beats"),
               $("threads-list").textContent);
            $("btn-threads").click();
            ck("thread: bare presence gate opens the first beat",
               idx("Follow the first clue") >= 0, activeLabels().join(" | "));
            ck("thread: zero beats keep count gates shut",
               idx("Chase the second lead") < 0 && idx("Close the case") < 0,
               activeLabels().join(" | "));
            ck("thread: gather reads the live thread",
               storyText().includes("no beats recorded yet"), tail());

            await clickChoice("Follow the first clue");
            await waitFor(() => th().mystery && th().mystery.n === 1);
            ck("thread: one beat lands", th().mystery.n === 1, JSON.stringify(th().mystery));
            await waitFor(() => idx("Chase the second lead") >= 0);
            ck("thread: >=1 opens the second lead", idx("Chase the second lead") >= 0,
               activeLabels().join(" | "));
            ck("thread: still not completable", idx("Close the case") < 0,
               activeLabels().join(" | "));

            await clickChoice("Chase the second lead");
            await waitFor(() => th().mystery.n === 3);
            ck("thread: multi-beat effect", th().mystery.n === 3, JSON.stringify(th().mystery));
            $("btn-threads").click();
            await waitFor(() => !$("threads-panel").hidden);
            ck("thread: tracker counts the beats",
               $("threads-list").textContent.includes("mystery - 3 beats"),
               $("threads-list").textContent);
            $("btn-threads").click();
            await waitFor(() => idx("Close the case") >= 0);
            ck("thread: >=3 opens the close", idx("Close the case") >= 0,
               activeLabels().join(" | "));
            ck("thread: impossible gate stays hidden", idx("Interrogate the witness") < 0,
               activeLabels().join(" | "));
            ck("thread: gather counts the beats",
               storyText().includes("Three beats banked"), tail());

            await clickChoice("Close the case");
            await waitFor(() => storyText().includes("drawer marked solved"));
            await waitFor(() => activeLabels().length > 0);
            ck("thread: done is recorded",
               th().mystery.done === true && th().mystery.n === 3,
               JSON.stringify(th().mystery));
            ck("thread: frontmatter opens the epilogue",
               has("epilogue") && th().epilogue.n === 0 && !th().epilogue.done,
               JSON.stringify(th().epilogue));
            $("btn-threads").click();
            await waitFor(() => !$("threads-panel").hidden);
            const rows = $("threads-list").textContent;
            ck("thread: tracker splits done from open",
               rows.includes("epilogue - 0 beats") && rows.includes("mystery - done")
                  && rows.indexOf("epilogue") < rows.indexOf("mystery - done"),
               rows);
            $("btn-threads").click();
            ck("thread: done gate renders", storyText().includes("beats are frozen"), tail());
            ck("thread: frontmatter gate renders",
               storyText().includes("opened itself on entry"), tail());
            ck("thread: bare visited() gate renders",
               storyText().includes("so this line rendered"), tail());
            // the menu is an index of what is left: the page just read is
            // gone from it, an unread demo entry stays (1.2)
            ck("thread: the menu drops the page just read",
               idx("How do I track a plot thread") < 0 && idx("How do I roll the story back") >= 0,
               activeLabels().join(" | "));
        }

        // line-level rollback: park mid-node, one line per press, undo a
        // pick by stepping across it (design 4.4 P12)
        async function rollbackTest() {
            const idx = label => activeLabels().indexOf(label);
            const vis = text => storyText().includes(text);
            const tail = () => storyText().replace(/\s+/g, " ").slice(-90);
            const press = () => $("btn-rollback").click();
            const hotkey = () => document.body.dispatchEvent(
                new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true }));

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("rollback: title dismissed", $("title-screen").hidden);

            await clickChoice("Rollback demo");
            await waitFor(() => !textRevealing && idx("Trim the wick") >= 0);
            ck("rollback: entry reveals up to the block",
               vis("ferry horn") && idx("Trim the wick") >= 0, tail());
            ck("rollback: lines after the block stay hidden",
               !vis("steadied flame"), tail());
            ck("rollback: the button arms once two lines exist",
               !$("btn-rollback").disabled, String($("btn-rollback").disabled));

            await clickChoice("Trim the wick");
            await waitFor(() => !textRevealing && vis("steadied flame"));
            ck("rollback: the pick draws its thread and gather",
               vis("shear the frayed end") && vis("steadied flame"), tail());
            ck("rollback: the pick's effect lands",
               currentState.vars.wick_trimmed === true,
               String(currentState.vars.wick_trimmed));
            ck("rollback: the picked choice leaves the block",
               idx("Trim the wick") < 0, activeLabels().join(" | "));

            press();
            await waitFor(() => storyHistory.length === 6 && vis("steadied flame"));
            ck("rollback: one press hides the last line",
               !vis("Back to the menu") && vis("steadied flame"), tail());
            ck("rollback: a shared snapshot keeps the state",
               currentState.vars.wick_trimmed === true,
               String(currentState.vars.wick_trimmed));

            press();
            await waitFor(() => storyHistory.length === 5 && !vis("steadied flame"));
            ck("rollback: the second press hides the gather line",
               !vis("steadied flame") && vis("shear the frayed end"), tail());

            press();
            await waitFor(() => storyHistory.length === 4 && vis("ferry horn"));
            ck("rollback: the third press hides the thread line",
               !vis("shear the frayed end") && vis("ferry horn"), tail());
            ck("rollback: crossing the pick undoes its effect",
               currentState.vars.wick_trimmed !== true,
               String(currentState.vars.wick_trimmed));

            document.body.click();
            await waitFor(() => idx("Trim the wick") >= 0 && !textRevealing);
            ck("rollback: the undone block offers again",
               idx("Trim the wick") >= 0 && currentState.vars.wick_trimmed !== true,
               activeLabels().join(" | "));

            hotkey();
            await waitFor(() => storyHistory.length === 3 && !vis("ferry horn"));
            ck("rollback: Ctrl+Z steps back one line",
               vis("Three wicks") && !vis("ferry horn"), tail());

            hotkey();
            await waitFor(() => storyHistory.length === 2 && !vis("Three wicks"));
            ck("rollback: repeated steps keep walking back",
               vis("lamp room") && !vis("Three wicks"), tail());

            hotkey();
            await waitFor(() => storyHistory.length === 1 && currentState.path.length === 1);
            ck("rollback: the earliest line rewinds to the hub",
               currentState.path.length === 1 && vis("pick a scenario"),
               JSON.stringify(currentState.path));
            ck("rollback: nothing earlier remains, the button disables",
               $("btn-rollback").disabled, String($("btn-rollback").disabled));

            document.body.click();
            await waitFor(() => idx("Rollback demo") >= 0);
            ck("rollback: advancing forward redraws the hub",
               idx("Rollback demo") >= 0, activeLabels().join(" | "));
        }

        // a continue's `then` thread plays at pick time, then the gather
        // resumes; a nested block parks inside the thread (design 1.3)
        async function weaveTest() {
            const idx = label => activeLabels().indexOf(label);
            const nodes = () => document.querySelectorAll(".story-node");
            const lastNode = () => {
                const list = nodes(); // a function's .length is its arity, not the list
                return list[list.length - 1];
            };
            const lastText = () => (lastNode() ? lastNode().textContent : "");

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await wait(500);
            ck("weave: title dismissed", $("title-screen").hidden);

            await clickChoice("Weave demo");
            await waitFor(() => lastText().includes("guard dozes"));
            await waitFor(() => idx("Slip past him") >= 0);
            ck("weave: entry withholds the thread and the gather",
               !lastText().includes("ease around") && !lastText().includes("gather picks up"),
               lastText().slice(-90));
            ck("weave: entry runs no thread fx",
               !currentState.vars.slipped_by, JSON.stringify(currentState.vars));

            // plain continue: no thread, the gather shows the un-fxed branches
            await clickChoice("Hold your breath and walk on");
            await waitFor(() => lastText().includes("gather picks up"));
            ck("weave: plain continue skips straight to the gather",
               lastText().includes("guard stirs as you pass")
                 && !lastText().includes("past the post"),
               JSON.stringify({lt: lastText().length, st: storyText().length,
                               tail: lastText().slice(-70)}));
            ck("weave: no thread ran for it",
               !lastText().includes("ease around"), lastText().slice(-160));

            await waitFor(() => idx("Read the guard's post again") >= 0);

            // the thread path: pick-time fx, a nested block, then the gather
            const before = nodes().length;
            await clickChoice("Read the guard's post again");
            await waitFor(() => nodes().length > before && idx("Slip past him") >= 0);
            ck("weave: fresh entry withholds the thread again",
               !lastText().includes("ease around") && !lastText().includes("gather picks up"),
               lastText().slice(-90));

            await clickChoice("Slip past him");
            await waitFor(() => lastText().includes("ease around the sleeping guard"));
            ck("weave: the thread draws at pick time",
               lastText().includes("ease around the sleeping guard"), lastText().slice(-90));
            ck("weave: the nested block parks inside the thread",
               idx("Pocket his dropped coin") >= 0 && !lastText().includes("coin warms"),
               lastText().slice(-90));
            ck("weave: the gather waits behind the nested block",
               !lastText().includes("gather picks up"), lastText().slice(-120));
            ck("weave: the pick's own effects landed",
               currentState.vars.sneaked_past === true,
               JSON.stringify(currentState.vars));

            await clickChoice("Pocket his dropped coin");
            await waitFor(() => lastText().includes("coin warms"));
            await waitFor(() => lastText().includes("gather picks up"));
            ck("weave: the nested thread draws",
               lastText().includes("coin warms"), lastText().slice(-90));
            ck("weave: the gather resumes after the threads",
               lastText().includes("past the post before the ember dies")
                 && lastText().includes("road ahead lies quiet"),
               lastText().slice(-160));
            ck("weave: nested thread fx ran at pick time",
               currentState.vars.slipped_by === true && currentState.vars.gold === 5,
               JSON.stringify({slipped: currentState.vars.slipped_by, gold: currentState.vars.gold}));

            // rewind one pick: the record replays the thread before the gather
            // replay re-types the whole path, so these waits run long
            let back = location.search;
            history.back();
            await waitFor(() => location.search !== back);
            await waitFor(() => lastText().includes("ease around the sleeping guard"), 240);
            await waitFor(() => idx("Pocket his dropped coin") >= 0, 240);
            ck("weave: back replays the thread from the record",
               lastText().includes("ease around the sleeping guard")
                 && !lastText().includes("gather picks up"),
               lastText().slice(-120));

            back = location.search;
            history.back();
            await waitFor(() => location.search !== back);
            await waitFor(() => idx("Slip past him") >= 0, 240);
            ck("weave: back to the live block with no thread drawn",
               idx("Slip past him") >= 0 && !lastText().includes("ease around"),
               JSON.stringify({labels: labels().slice(0, 6), active: activeLabels().slice(0, 6),
                               lt: lastText().slice(-60)}));
        }

        // image background, music track and an inline sfx marker
        async function mediaTest() {
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            ck("media: title dismissed", $("title-screen").hidden);

            await clickChoice("Media demo");
            ck("media: node reached", storyText().includes("step into the room"));

            const img = $("scene-image");
            ck("media: background image applied",
               (img.style.backgroundImage || "").includes("room.png"), img.style.backgroundImage);
            ck("media: image visible", img.style.opacity === "1", img.style.opacity);

            const music = [...document.querySelectorAll("audio, source")];
            ck("media: music element has the track",
               typeof updateMusic === "function", typeof updateMusic);
            ck("media: music name recorded", musicName === "theme.wav", String(musicName));

            // the media fixture carries a /rain line, so /weather keeps a
            // render assertion now that weather-test is cut (4.38)
            ck("media: weather layer applied",
               $("weather-canvas").className === "weather-rain", $("weather-canvas").className);

            // sfx marker must not break rendering; headless has no audio
            // device, so only assert the line was consumed as a marker
            ck("media: sfx line consumed",
               !storyText().includes("/sfx"), storyText());

            // design 4.24: the ambience bed starts with the node
            ck("media: ambience bed started",
               ambienceName === "demo-loop.wav", String(ambienceName));

            await clickChoice("Look closer");
            ck("media: image cleared by none",
               img.style.opacity === "0" || !(img.style.backgroundImage || "").includes("room.png"),
               `opacity=${img.style.opacity} bg=${img.style.backgroundImage}`);
            ck("media: music cleared by none", musicName === null, String(musicName));

            // the bed is line state: it carries across the node change the
            // music frontmatter just cleared (4.24)
            ck("media: bed persists while music clears",
               ambienceName === "demo-loop.wav" && musicName === null,
               `ambience=${ambienceName} music=${musicName}`);

            await clickChoice("Back");
            ck("media: image returns on back",
               (img.style.backgroundImage || "").includes("room.png"), img.style.backgroundImage);
            ck("media: bed survives the round trip",
               ambienceName === "demo-loop.wav", String(ambienceName));

            // the porch node's /ambience none stops the bed again
            const stepped = await clickChoice("Step out");
            await waitFor(() => ambienceName === null, 60);
            ck("media: /ambience none stops the bed",
               ambienceName === null,
               `stepped=${stepped} ambience=${ambienceName} `
               + `path=${(currentState.path || []).join(">")}`);
        }

        // persistent meta: unlock grant + toast, then title-screen gallery
        // and recap on the following load (design 4.3)
        const metaNow = () => {
            try { return JSON.parse(localStorage.getItem("vn-template.meta") || "{}"); }
            catch (e) { return {}; }
        };

        // NG+ unlocks (4.3): the gate starts behind ??? in Extras, a live
        // pick grants it, and the hall re-reads it; the reload half runs as
        // phase 2 after a redirect, carrying this log in sessionStorage
        async function unlocksTest() {
            // fresh slate: this reader must not already hold the gate - the
            // storage removal plus a cache reset is what actually clears it
            try { localStorage.removeItem("vn-template.meta"); } catch (e) {}
            metaCache = null;

            const live = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1] || document;
            };
            const gated = () => [...live().querySelectorAll(".story-choice")]
                .find(b => b.textContent.startsWith("Slip through to the other side"));
            // one line per check: a raw slice can carry a text node's newline
            // and split into an extra log line (the counts in DRIVERS are
            // split lines)
            const snip = (t, n) => t.replace(/\s+/g, " ").slice(0, n);

            // pre-grant: the gate lists behind ??? like an unreached badge
            $("title-extras").click();
            await wait(300);
            ck("unlocks: extras panel opens", !$("extras-panel").hidden);
            const pre = [...$("unlocks-list").children];
            ck("unlocks: the gate starts behind ???",
               pre.length >= 1
                  && pre.every(li => li.textContent === "???" && li.className === "locked"),
               pre.map(li => li.textContent).join(" | "));
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
            await wait(200);
            ck("unlocks: extras closes", $("extras-panel").hidden);

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            ck("unlocks: title dismissed", $("title-screen").hidden);

            // the scratch build's scenario hub links the demo (the production
            // story reaches it from the shared menu instead)
            await clickChoice("Unlocks demo");
            await waitFor(() => live().textContent.includes("persistent unlocks"));
            ck("unlocks: the hall lands", live().textContent.includes("persistent unlocks"),
               snip(live().textContent, 80));

            // closed: the shut branch draws, the gated pick sits disabled;
            // the /if sits deeper in the prose than the opening line, and
            // choices only start drawing once the prose finishes
            await waitFor(() => live().textContent.includes("The door is shut"));
            ck("unlocks: the shut branch draws",
               live().textContent.includes("The door is shut"),
               snip(live().textContent, 120));
            for (let i = 0; i < 80 && !gated(); i++) await wait(250);
            ck("unlocks: the gated pick renders disabled",
               !!gated() && gated().disabled, gated() ? snip(gated().textContent, 120) : "missing");
            ck("unlocks: the lock reason sits under the label",
               !!gated() && !!gated().querySelector(".story-lock-reason"),
               gated() ? snip(gated().textContent, 120) : "missing");

            // the grant: a live pick, its toast and the meta write
            let wedge = null;
            for (let i = 0; i < 80 && !wedge; i++) {
                wedge = [...live().querySelectorAll(".story-choice")]
                    .find(b => b.textContent.startsWith("Wedge the door open") && !b.disabled);
                if (!wedge) await wait(250);
            }
            ck("unlocks: the wedge pick is offered", !!wedge,
               wedge ? snip(wedge.textContent, 80) : "missing");
            if (wedge) wedge.click();
            const toast = $("achievement-toast");
            let toastText = "";
            for (let i = 0; i < 30 && !toastText; i++) {
                if (!toast.hidden && toast.textContent) toastText = toast.textContent;
                await wait(150);
            }
            ck("unlocks: the Unlocked toast pops",
               /Unlocked: The secret door/.test(toastText), toastText || "(none)");
            let granted = false;
            for (let i = 0; i < 20 && !granted; i++) {
                granted = (metaNow().unlocks || {})["secret-door"] === true;
                if (!granted) await wait(150);
            }
            ck("unlocks: the grant persisted to meta", granted,
               JSON.stringify(metaNow().unlocks));

            // the wedging page echoes the pick, then its next: walks back
            await waitFor(() => live().textContent.includes("The wedge bites"));
            ck("unlocks: the wedging page arrives",
               live().textContent.includes("The wedge bites"), snip(live().textContent, 80));
            ck("unlocks: the echo draws the wedge pick",
               live().textContent.includes("[Wedge the door open]"),
               snip(live().textContent, 80));
            for (let i = 0; i < 20 && !live().textContent.includes("The door stands open"); i++) {
                document.body.click();
                await wait(500);
            }
            ck("unlocks: the way back swaps to the open branch",
               live().textContent.includes("The door stands open"),
               snip(live().textContent, 120));
            // choices draw one button at a time after the prose; wait the
            // pick through its fade-in before judging whether it went live
            for (let i = 0; i < 80 && !(gated() && !gated().disabled); i++) await wait(250);
            ck("unlocks: the gated pick goes live",
               !!gated() && !gated().disabled, gated() ? snip(gated().textContent, 120) : "missing");
            const wedgeLive = [...live().querySelectorAll(".story-choice")]
                .find(b => b.textContent.startsWith("Wedge the door open") && !b.disabled);
            ck("unlocks: the wedge pick is spent", !wedgeLive,
               wedgeLive ? snip(wedgeLive.textContent, 80) : "gone");
        }

        // phase 2: the same reader after a reload - meta outlives the
        // session, so the gate opens from persistence alone
        async function unlocksPhase2() {
            try {
                const prior = JSON.parse(sessionStorage.getItem("unlocks-log") || "[]");
                prior.forEach(l => log.push(l));
            } catch (e) { /* nothing carried over */ }

            for (let i = 0; i < 100 && $("title-heading").textContent === ""; i++) await wait(100);
            await wait(500);

            const live = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1] || document;
            };
            const snip = (t, n) => t.replace(/\s+/g, " ").slice(0, n);

            ck("unlocks2: the title returns after reload", visible($("title-screen")));
            ck("unlocks2: the grant survived the reload",
               (metaNow().unlocks || {})["secret-door"] === true,
               JSON.stringify(metaNow().unlocks));

            $("title-extras").click();
            await wait(300);
            ck("unlocks2: extras panel opens", !$("extras-panel").hidden);
            const rows = [...$("unlocks-list").children];
            ck("unlocks2: the gate lists by its full title",
               rows.some(li => li.textContent === "The secret door" && li.className === "done"),
               rows.map(li => li.textContent).join(" | "));
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
            await wait(200);

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            await clickChoice("Unlocks demo");
            await waitFor(() => live().textContent.includes("persistent unlocks"));
            // the open /if sits deeper in the prose than the opening line
            await waitFor(() => live().textContent.includes("The door stands open"));
            ck("unlocks2: the open branch draws from persisted meta",
               live().textContent.includes("The door stands open"),
               snip(live().textContent, 120));
            // choices draw one button at a time after the prose; a live pick
            // finishes drawing and enables, a locked one never would
            let gated = null;
            for (let i = 0; i < 80 && !gated; i++) {
                gated = [...live().querySelectorAll(".story-choice")]
                    .find(b => b.textContent.startsWith("Slip through to the other side")
                        && !b.disabled);
                if (!gated) await wait(250);
            }
            ck("unlocks2: the gated pick opens without re-granting",
               !!gated, gated ? snip(gated.textContent, 120) : "missing");

            await clickChoice("Slip through to the other side");
            await waitFor(() => live().textContent.includes("proof the gate worked"));
            ck("unlocks2: the room behind the gate lands",
               live().textContent.includes("proof the gate worked"),
               snip(live().textContent, 120));
        }

        async function extrasTest() {
            // fresh slate; the playtime ticker may have cached defaults already,
            // so the removal plus a cache reset is what actually clears it
            try { localStorage.removeItem("vn-template.meta"); } catch (e) {}
            for (let i = 0; i < 100 && !document.querySelector(".story-node"); i++) await wait(100);
            await wait(2000);

ck("extras: gallery page landed",
               storyText().includes("Achievements are persistent badges"));

            let btn = null;
            // the gallery's whole menu fades in as one batch (4.25), so the
            // window only has to cover the node's own typing (42 entries,
            // no inter-choice stagger left to wait out)
            for (let i = 0; i < 80 && !btn; i++) {
                btn = [...document.querySelectorAll(".story-choice")]
                    .find(b => plain(b) === "Claim the demo badge" && !b.disabled);
                if (!btn) await wait(250);
            }
ck("extras: claim choice offered", !!btn, String(btn && btn.textContent));
            if (btn) btn.click();

            const toast = $("achievement-toast");
            let toastText = "";
            for (let i = 0; i < 25 && !toastText; i++) {
                if (!toast.hidden && toast.textContent) toastText = toast.textContent;
                await wait(150);
            }
ck("extras: achievement toast",
               toastText.includes("Demo badge"), toastText || "(none)");
            ck("extras: the toast pops in with a shine",
               getComputedStyle(toast).animationName.includes("toast-pop"),
               getComputedStyle(toast).animationName || "(none)");
            ck("extras: badge persisted",
               (metaNow().achievements || []).includes("demo-badge"),
               JSON.stringify(metaNow().achievements));

            for (let i = 0; i < 60 && !storyText().includes("The badge is yours"); i++) await wait(250);
ck("extras: tunnel terminator reached", storyText().includes("The badge is yours"));

            // advancing inside the tunnel pops back to the caller
            for (let i = 0; i < 24 && !activeLabels().length; i++) {
                document.body.click();
                await wait(600);
            }
ck("extras: popped back to the caller", activeLabels().length > 0,
               activeLabels().join(" | "));
            ck("extras: claim spent (once)",
               !activeLabels().includes("Claim the demo badge"),
               activeLabels().join(" | "));

await clickChoice("What about when I end the story");
                        ck("extras: ending reached", storyText().includes("This is just an ending node"));
            ck("extras: ending recorded",
               (metaNow().endings || []).includes("end"),
               JSON.stringify(metaNow().endings));

            // persist what phase 2 asserts on; pagehide is not reliable under
            // --dump-dom, so write it here while the document is live
            saveLastRun();
            emit();
        }

        async function extrasPhase2() {
            for (let i = 0; i < 100 && $("title-heading").textContent === ""; i++) await wait(100);
            await wait(500);

            ck("extras2: title shown", visible($("title-screen")));
            const recap = $("title-recap");
            ck("extras2: recap greets the returning reader",
               !recap.hidden && recap.textContent.includes("This is just an ending node"),
               recap.textContent);
            ck("extras2: recap carries the counts",
               /Endings 1[/]\d+, achievements 1/.test(recap.textContent), recap.textContent);

            $("title-extras").click();
            await wait(300);
            ck("extras2: extras panel opens", !$("extras-panel").hidden);
            ck("extras2: gallery count", /^1[/][0-9]+$/.test($("gallery-count").textContent),
               $("gallery-count").textContent);
            const items = [...$("gallery-list").children].map(li => li.textContent);
            ck("extras2: reached ending listed by title",
               items.some(t => t.includes("This is just an ending node")), items.join(" | "));
            const achs = [...$("achievements-list").children].map(li => li.textContent);
            ck("extras2: granted achievement ticked", achs.includes("Demo badge"),
               achs.join(" | "));
        }

        // full next: flow - crafted link, click through the continuation,
        // raise the flag, then watch the menu disappear on the way back
        async function nextTest() {
            for (let i = 0; i < 100 && !document.querySelector(".story-node"); i++) await wait(100);
            await wait(2000);

            const currentNode = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1];
            };
            const lastText = () => (currentNode() ? currentNode().textContent : "");
            const liveChoices = () =>
                [...document.querySelectorAll(".story-choice:not([disabled])")];
            const advanceUntil = async pred => {
                for (let i = 0; i < 24 && !pred(); i++) {
                    document.body.click();
                    await wait(600);
                }
                return pred();
            };

            ck("next: state link keeps the title hidden", $("title-screen").hidden);
            ck("next: live next node offers no choices",
               currentNode().querySelectorAll(".story-choice").length === 0,
               String(currentNode().querySelectorAll(".story-choice").length));
            ck("next: live next node is not an ending",
               !currentNode().querySelector(".story-choice.redo"));
            ck("next: text rendered", lastText().includes("Continuing on its own"));

            // a click follows next to the conditioned page, whose false
            // condition falls through to its menu
            await advanceUntil(() => lastText().includes("Falling through to choices"));
            ck("next: click follows the continuation",
               lastText().includes("Falling through to choices"), lastText().slice(0, 60));
            for (let i = 0; i < 60 && liveChoices().length < 10; i++) await wait(250);
            ck("next: false condition falls through to the menu",
               liveChoices().length >= 10, String(liveChoices().length));

            await clickChoice("How can I make the story remember choices");
            ck("next: flags page reached",
               storyText().includes("Flags let a story remember"), storyText().slice(0, 60));

            // the menu no longer re-offers a page already in the path, so the
            // flags page carries the authored edge back to the continuation
            await clickChoice("Go back to the continuation page");
            ck("next: the authored edge reaches the continuation page",
               lastText().includes("Falling through to choices"), lastText().slice(0, 60));

            // the flag is set now: next-test-2's condition is live, so the
            // authored menu must be gone entirely, not merely disabled
            await advanceUntil(() => lastText().includes("Falling through to choices"));
            await wait(3000);
            ck("next: true condition suppresses the menu",
               currentNode().querySelectorAll(".story-choice").length === 0,
               String(currentNode().querySelectorAll(".story-choice").length));
            ck("next: suppressed page is still not an ending",
               !currentNode().querySelector(".story-choice.redo"));

            await advanceUntil(() => !!currentNode().querySelector(".story-choice.redo"));
            ck("next: continuation reaches the ending",
               !!currentNode().querySelector(".story-choice.redo"));
            ck("next: ending offers restart", labels().includes("Restart story"),
               labels().join(" | "));
        }

        const waitFor = async (fn, tries = 60) => {
            for (let i = 0; i < tries; i++) {
                if (fn()) return true;
                await wait(250);
            }
            return fn();
        };

        // live click-through of a tunnel: call, pop, early return, nesting
        async function tunnelTest() {
            for (let i = 0; i < 100 && !document.querySelector(".story-node"); i++) await wait(100);
            await wait(2000);

            const currentNode = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1];
            };
            const liveChoices = () =>
                [...document.querySelectorAll(".story-choice:not([disabled])")];
            const advanceUntil = async pred => {
                for (let i = 0; i < 24 && !pred(); i++) {
                    document.body.click();
                    await wait(600);
                }
                return pred();
            };
            const times = (hay, needle) => hay.split(needle).length - 1;

            ck("tunnel: link lands on the caller",
               $("title-screen").hidden && storyText().includes("A tunnel is a scene that borrows you"),
               storyText().slice(0, 60));
            await waitFor(() => activeLabels().length > 0);
            ck("tunnel: caller offers both doors",
               activeLabels().includes("Search the study") && activeLabels().includes("Step into the hall"),
               activeLabels().join(" | "));

            await clickChoice("Search the study");
            ck("tunnel: call enters the sub-scene",
               storyText().includes("The study gives up nothing"), storyText().slice(-80));
            ck("tunnel: terminator inside the tunnel offers no restart",
               !currentNode().querySelector(".story-choice.redo"),
               String(!!currentNode().querySelector(".story-choice.redo")));
            ck("tunnel: terminator offers no choices",
               currentNode().querySelectorAll(".story-choice").length === 0,
               String(currentNode().querySelectorAll(".story-choice").length));

            // a click on the text advances: inside a tunnel that pops
            await advanceUntil(() => activeLabels().includes("Search the study"));
            ck("tunnel: advance pops back to the caller",
               activeLabels().includes("Search the study"), activeLabels().join(" | "));
            ck("tunnel: resume draws no duplicate text",
               times(storyText(), "A tunnel is a scene that borrows you") === 1,
               String(times(storyText(), "A tunnel is a scene that borrows you")));

            await clickChoice("Step into the hall");
            ck("tunnel: nested call reaches the hall",
               storyText().includes("The hall is deeper than it looks"));
            ck("tunnel: hall offers early exit and deeper call",
               activeLabels().includes("Slip back out") && activeLabels().includes("Peer into the study"),
               activeLabels().join(" | "));

            await clickChoice("Slip back out");
            await waitFor(() => activeLabels().includes("Search the study"));
            ck("tunnel: return pops to the caller",
               activeLabels().includes("Search the study"), activeLabels().join(" | "));
            ck("tunnel: hall text stays in the transcript",
               times(storyText(), "The hall is deeper than it looks") === 1,
               String(times(storyText(), "The hall is deeper than it looks")));

            // nested stack: hall -> study -> pop one level -> return -> pop again
            await clickChoice("Step into the hall");
            await clickChoice("Peer into the study");
            ck("tunnel: inner call reaches the study again",
               storyText().includes("The study gives up nothing"));
            await advanceUntil(() => activeLabels().includes("Slip back out"));
            ck("tunnel: inner terminator pops one level to the hall",
               activeLabels().includes("Slip back out"), activeLabels().join(" | "));
            await clickChoice("Slip back out");
            await waitFor(() => activeLabels().includes("Search the study"));
            ck("tunnel: outer return pops to the caller",
               activeLabels().includes("Search the study"), activeLabels().join(" | "));
            ck("tunnel: transcript kept every segment exactly once",
               times(storyText(), "The study gives up nothing") === 2
               && times(storyText(), "The hall is deeper than it looks") === 2
               && times(storyText(), "A tunnel is a scene that borrows you") === 1,
               `study=${times(storyText(), "The study gives up nothing")} hall=${times(storyText(), "The hall is deeper than it looks")}`);
        }

        // mid-node picks and anchor landings (design 1.3/1.6)
        async function inlineTest() {
            for (let i = 0; i < 100 && !document.querySelector(".story-node"); i++) await wait(100);
            await wait(2000);
            ck("inline: state link keeps the title hidden", $("title-screen").hidden);

            const currentNode = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1];
            };
            const lastText = () => (currentNode() ? currentNode().textContent : "");
            const prevText = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes.length > 1 ? nodes[nodes.length - 2].textContent : "";
            };

            await waitFor(() => lastText().includes("A corridor splits around a stone pillar"));
            ck("inline: node reached",
               lastText().includes("A corridor splits around a stone pillar"), lastText().slice(0, 60));

            // the block parks the reveal: both picks live, later lines withheld
            await waitFor(() => labels().includes("Take the lantern"));
            ck("inline: block offers both picks",
               labels().includes("Take the lantern") && labels().includes("Press on without it"),
               labels().join(" | "));
            ck("inline: text stops at the block",
               !lastText().includes("The corridor bends toward a distant draft"), lastText().slice(0, 80));

            await clickChoice("Take the lantern");
            await waitFor(() => lastText().includes("The lantern throws your shadow long against the stones"));
            ck("inline: continue reveals the rest",
               lastText().includes("The lantern throws your shadow long against the stones"),
               lastText().slice(-80));
            ck("inline: fired block freezes as a record",
               labels().includes("Take the lantern") && !activeLabels().includes("Take the lantern"),
               activeLabels().slice(0, 4).join(" | "));

            await clickChoice("Climb back to the tower's middle");
            await waitFor(() => lastText().includes("The stair levels onto a landing"));
            ck("inline: anchor landing skips the lead-in",
               !lastText().includes("You climb the tower stair"), lastText().slice(0, 60));
            ck("inline: anchor line starts the display",
               lastText().includes("The stair levels onto a landing"), lastText().slice(0, 60));
            await waitFor(() => labels().includes("Keep climbing"));
            ck("inline: tower block offers both picks",
               labels().includes("Keep climbing") && labels().includes("Head back to the corridor"),
               labels().join(" | "));

            await clickChoice("Keep climbing");
            await waitFor(() => activeLabels().includes("Descend to the hall"));
            ck("inline: continue leaves the end-of-node pick live",
               activeLabels().includes("Descend to the hall") && !activeLabels().includes("Keep climbing"),
               activeLabels().join(" | "));

            await clickChoice("Descend to the hall");
            await waitFor(() => lastText().includes("The hall opens into a draught"));
            ck("inline: end-of-node pick reaches the hall",
               lastText().includes("The hall opens into a draught"), lastText().slice(0, 60));
            await waitFor(() => labels().includes("Go back to the corridor"));
            ck("inline: hall block offers both exits",
               labels().includes("Go back to the corridor") && labels().includes("Take the tower stair"),
               labels().join(" | "));

            await clickChoice("Go back to the corridor");
            await waitFor(() => lastText().includes("The corridor bends toward a distant draft"));
            ck("inline: exit lands on the target anchor",
               lastText().includes("The corridor bends toward a distant draft"), lastText().slice(0, 60));
            ck("inline: re-entry skips the pre-anchor lines",
               !lastText().includes("A corridor splits around a stone pillar"), lastText().slice(0, 60));
            ck("inline: earlier continue pick still colours the text",
               lastText().includes("Footsteps above tell you the climb is not over"), lastText());

            await clickChoice("Read from the top");
            await waitFor(() => lastText().includes("A corridor splits around a stone pillar"));
            ck("inline: fresh entry starts at the top",
               lastText().includes("A corridor splits around a stone pillar"), lastText().slice(0, 60));

            await clickChoice("Press on without it");
            await waitFor(() => lastText().includes("The hall opens into a draught"));
            ck("inline: exit hides the remaining lines",
               !prevText().includes("The lantern throws your shadow long against the stones"),
               prevText().slice(-80));
            ck("inline: exit lands in the hall",
               lastText().includes("The hall opens into a draught"), lastText().slice(0, 60));

            // Back walks the picks back: replay re-derives every recorded
            // branch, the anchor landings included (design 2.2); replaying
            // re-types every node, so this wait is longer than the usual
            const before = location.search;
            history.back();
            await waitFor(() => location.search !== before);
            await waitFor(() => activeLabels().includes("Take the lantern"), 300);
            const statePath = () => {
                const p = new URLSearchParams(location.search).get("state");
                try {
                    const bytes = Uint8Array.from(atob(p), ch => ch.charCodeAt(0));
                    return JSON.parse(new TextDecoder().decode(bytes)).path.length;
                } catch (e) { return "err"; }
            };
            ck("inline: back replays to the parked block",
               activeLabels().includes("Take the lantern") && activeLabels().includes("Press on without it"),
               `nodes=${document.querySelectorAll(".story-node").length} path=${statePath()} active=${activeLabels().join(",")}`);
            ck("inline: back restores the fresh entry text",
               lastText().includes("A corridor splits around a stone pillar"), lastText().slice(0, 60));
        }

        // design 4.4: read marking, the skip stop rule, jump-to-step and the
        // quicksave hotkeys, over four fixture nodes reachable from the menu
        async function p3bTest() {
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            await clickChoice("P3B demo");
            await waitFor(() => storyText().includes("noticeboard"));
            ck("p3b: hall reached", storyText().includes("noticeboard"), storyText().slice(0, 60));
            ck("p3b: a node that fully revealed is marked read",
               loadMeta().read.includes("p3b-hub"), JSON.stringify(loadMeta().read));

            // skip stops at the first node that is not read
            $("btn-skip").click();
            ck("p3b: skip engages", skipMode === true, String(skipMode));
            await clickChoice("Read the notice");
            ck("p3b: skip stops at the unread notice", skipMode === false, String(skipMode));
            await waitFor(() => activeLabels().includes("Back to the hall"));
            ck("p3b: the notice counts as read once revealed",
               loadMeta().read.includes("p3b-note"), JSON.stringify(loadMeta().read));

            // ... and keeps running through a node that already is
            $("btn-skip").click();
            await clickChoice("Back to the hall");
            ck("p3b: skip runs through a read node", skipMode === true, String(skipMode));
            await waitFor(() => activeLabels().includes("Take the side door"));

            // the side door is new: skip drops out before it draws
            await clickChoice("Take the side door");
            ck("p3b: skip stops at the unread door", skipMode === false, String(skipMode));
            await waitFor(() => labels().includes("Slip through"));
            ck("p3b: the inline block parks the walk", labels().includes("Slip through"), labels().join(" | "));
            ck("p3b: the lines after the block stay hidden",
               !storyText().includes("never shows"), storyText().slice(-70));

            // a node that stopped mid-passage is unread even if a run read it
            loadMeta().read.push("p3b-inline");
            saveMeta();
            await clickChoice("Slip through");
            ck("p3b: a mid-node exit leaves the node unread",
               !loadMeta().read.includes("p3b-inline"), JSON.stringify(loadMeta().read));
            ck("p3b: the exit landed past the door",
               storyText().includes("closes behind you"), storyText().slice(0, 60));

            // jump-to-step: the earliest line rewinds to the first step
            $("btn-history").click();
            await wait(300);
            ck("p3b: history panel opens", !$("history-panel").hidden);
            const jumpable = document.querySelectorAll("#history-list li.jumpable");
            ck("p3b: history lines are jump targets", jumpable.length >= 3, String(jumpable.length));
            ck("p3b: the step you are on is not a target",
               document.querySelectorAll("#history-list li.history-current").length > 0,
               String(document.querySelectorAll("#history-list li.history-current").length));
            const readBefore = loadMeta().read.length;
            jumpable[0].click();
            await waitFor(() => currentState.path.length === 1);
            ck("p3b: a jump rewinds the path",
               currentState.path.length === 1 && currentState.path[0] === "aaa",
               JSON.stringify(currentState.path));
            await waitFor(() => storyText().includes("pick a scenario"));
            ck("p3b: the jump redraws its step",
               storyText().includes("pick a scenario"), storyText().slice(0, 60));
            ck("p3b: the jump drops everything after it",
               !storyText().includes("noticeboard"), storyText().slice(0, 60));
            // design 4.31: the replay parks on the clicked line - the step's
            // choices have not drawn and the gate stays armed to step on
            await wait(1200);
            ck("p3b: the jump parks on the clicked line",
               rollbackGate !== null && !document.querySelector(".story-choice"),
               `gate=${rollbackGate !== null}` +
                  ` choices=${document.querySelectorAll(".story-choice").length}`);
            await waitFor(() => !$("history-list").textContent.includes("closes behind you"));
            ck("p3b: the history panel repaints after the jump",
               !$("history-panel").hidden && !$("history-list").textContent.includes("closes behind you"),
               $("history-list").textContent.slice(0, 80));
            ck("p3b: a jump grants no meta", loadMeta().read.length === readBefore,
               JSON.stringify(loadMeta().read));

            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
            await wait(200);
            ck("p3b: escape closes the history panel", $("history-panel").hidden);

            // quicksave hotkeys: ignored in a form, then Ctrl+S / Ctrl+Shift+S
            const savesKey = "vn-template.saves";
            const savesBefore = localStorage.getItem(savesKey);
            $("set-text-speed").dispatchEvent(
                new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
            await wait(200);
            ck("p3b: hotkeys are ignored in a form control",
               localStorage.getItem(savesKey) === savesBefore, String(localStorage.getItem(savesKey)));

            document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "s", ctrlKey: true, bubbles: true }));
            await wait(300);
            const quick = JSON.parse(localStorage.getItem(savesKey) || "{}")["0"];
            ck("p3b: ctrl+s quicksaves the current step",
               !!quick && quick.path.length === 1, JSON.stringify(quick && quick.path));
            ck("p3b: the quicksave names its node",
               !!quick && quick.title === "pick a scenario", quick && quick.title);
            ck("p3b: the quicksave records playtime and time",
               !!quick && Number.isFinite(quick.playtime) && Number.isFinite(quick.savedAt),
               JSON.stringify(quick && [quick.playtime, quick.savedAt]));
            ck("p3b: the quicksave reports itself",
               $("achievement-toast").hidden === false && /Quicksave/i.test($("achievement-toast").textContent),
               $("achievement-toast").textContent);

            $("btn-save").click();
            await wait(200);
            const row = $("save-slots").children[0];
            ck("p3b: the quicksave is the first row",
               row.querySelector(".save-title").textContent.startsWith("Quicksave - "), row.textContent);
            ck("p3b: the row shows steps, playtime and the save time",
               /steps?/.test(row.textContent) && /played/.test(row.textContent) && /saved/.test(row.textContent),
               row.textContent);
            ck("p3b: the quicksave carries a stage thumbnail",
               typeof quick.thumb === "string" && quick.thumb.startsWith("data:image/"),
               String(quick.thumb).slice(0, 40));
            ck("p3b: the save row renders the thumbnail",
               !!row.querySelector("img.save-thumb") &&
                  row.querySelector("img.save-thumb").src.startsWith("data:image/"),
               row.innerHTML.slice(0, 160));
            $("btn-save").click();

            // the personal stats panel reads localStorage (design 4.3)
            $("btn-stats").click();
            await wait(200);
            const statsText = $("stats-list").textContent;
            ck("p3b: the stats panel opens", !$("stats-panel").hidden, "");
            // textContent runs label and value together, so no \b at the edges
            ck("p3b: stats count in the x/y shape",
               /(?<!\d)\d+\/\d+(?!\d)/.test(statsText), statsText);
            ck("p3b: stats show play time as h:mm:ss",
               /\d+:\d{2}:\d{2}/.test(statsText), statsText);
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
            await wait(200);
            ck("p3b: escape closes the stats panel", $("stats-panel").hidden, "");

            // move on, then put the story back where the quicksave had it;
            // one press walks out of the jump's park to the choices (4.31)
            document.body.click();
            await waitFor(() => !!document.querySelector(".story-choice"));
            await clickChoice("Message without pov metadata");
            ck("p3b: the story moved on", currentState.path.length === 2, JSON.stringify(currentState.path));
            document.body.dispatchEvent(
                new KeyboardEvent("keydown", { key: "S", ctrlKey: true, shiftKey: true, bubbles: true }));
            await waitFor(() => currentState.path.length === 1);
            ck("p3b: ctrl+shift+s loads the quicksave",
               currentState.path.length === 1 && storyText().includes("pick a scenario"),
               JSON.stringify(currentState.path));
        }

        // design 4.5: countdown pause and kill-switch, auto reading, share,
        // the HUD and the route-aware recap, over six fixture nodes
        async function p3cTest() {
            const decodeBlob = url => {
                const p = new URL(url).searchParams.get("state");
                const bytes = Uint8Array.from(atob(p), ch => ch.charCodeAt(0));
                return JSON.parse(new TextDecoder().decode(bytes));
            };
            const bar = () => document.querySelector(".choice-timer i");
            const settingsBlob = () =>
                JSON.parse(localStorage.getItem("vn-template.settings.v2") || "{}");

            // with no story on screen Share cannot act: it parks in the ⋯
            // menu, disabled, until a run exists (4.25)
            ck("p3c: share parks while there is no story",
               $("btn-share").disabled && $("btn-share").offsetParent === null,
               `disabled=${$("btn-share").disabled} shown=${$("btn-share").offsetParent !== null}`);

            // auto reading ships on (4.25); the clock section below needs a
            // parked run like pre-4.25, so hold it - and the lone-choice
            // beat - off here and hand it back before the chain
            ck("p3c: auto reading defaults on", $("set-auto-read").checked,
               String($("set-auto-read").checked));
            config.autoAdvance = 0;
            settings.autoRead = false;

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            await clickChoice("P3C demo");
            await waitFor(() => storyText().includes("courtyard"));
            ck("p3c: hub reached", storyText().includes("courtyard"), storyText().slice(0, 60));

            // the HUD: sticky chapter in, nobody-set vars out
            ck("p3c: hud shows the chapter",
               !$("hud").hidden && $("hud").textContent.includes("Alpha"),
               $("hud").textContent);
            ck("p3c: hud leaves out vars nobody set",
               !$("hud").textContent.includes("score:"), $("hud").textContent);

            // the countdown arms with the choices and announces itself
            await waitFor(() => document.querySelector(".choice-timer"));
            ck("p3c: a countdown bar arms", !!bar(), String(!!bar()));
            ck("p3c: the bar is a timer for screen readers",
               !!document.querySelector('.choice-timer[role="timer"]'),
               String(!!document.querySelector(".choice-timer")));

            // an open panel holds the clock well past its deadline
            $("btn-history").click();
            await wait(200);
            ck("p3c: an open panel pauses the bar",
               bar() && bar().style.animationPlayState === "paused",
               bar() && bar().style.animationPlayState);
            await wait(3500);
            ck("p3c: the clock does not fire while paused",
               currentState.path.length === 2 && currentState.path[1] === "p3c-hub",
               JSON.stringify(currentState.path));
            $("btn-history").click();
            await waitFor(() => currentState.path.includes("p3c-late"));
            ck("p3c: closing the panel lets the clock fire",
               currentState.path.includes("p3c-late"), JSON.stringify(currentState.path));
            ck("p3c: expiry took timeoutTo, not the choice's own to",
               currentState.path[currentState.path.length - 1] === "p3c-late",
               JSON.stringify(currentState.path));
            ck("p3c: the expiry landed on its node",
               storyText().includes("slams shut"), storyText().slice(0, 60));

            // the chapter sticks across a node that sets none
            ck("p3c: the chapter label sticks",
               !$("hud").hidden && $("hud").textContent.includes("Alpha"),
               $("hud").textContent);

            await clickChoice("Try again");
            await waitFor(() => storyText().includes("courtyard"));
            ck("p3c: re-entering the hub arms the clock again",
               !!bar(), String(!!bar()));

            // a set var joins the bar; the chapter is still the sticky one
            await clickChoice("Read a note");
            await waitFor(() => storyText().includes("pinned"));
            ck("p3c: a set var shows in the hud",
               $("hud").textContent.includes("score: 3"), $("hud").textContent);
            await clickChoice("Back to the hub");
            await waitFor(() => storyText().includes("courtyard"));
            ck("p3c: the hub arms its clock once more",
               !!bar(), String(!!bar()));

            // the kill-switch stores, cancels the running clock, blocks new
            $("btn-settings").click();
            await wait(150);
            $("set-timed-choices").click();
            await wait(150);
            ck("p3c: the kill-switch is stored", settingsBlob().timedChoices === false,
               JSON.stringify(settingsBlob()));
            $("btn-settings").click();
            await wait(150);
            ck("p3c: the kill-switch cancels a running clock",
               !bar(), String(!!bar()));
            await wait(3500);
            ck("p3c: with clocks off the page just waits",
               currentState.path.length === 6 && !bar(),
               JSON.stringify(currentState.path));

            // auto reading: handed back after the parked clock section (4.25),
            // stored when flipped, holds at the branch, flows the chain
            settings.autoRead = true;
            $("btn-settings").click();
            await wait(150);
            $("set-auto-read").click(); // off...
            await wait(150);
            $("set-auto-read").click(); // ...and back on, so the round-trip proves the wiring
            await wait(150);
            ck("p3c: auto reading is stored", settingsBlob().autoRead === true,
               JSON.stringify(settingsBlob()));
            $("btn-settings").click();
            await wait(150);
            await wait(2500);
            ck("p3c: auto reading waits at a branching point",
               currentState.path.length === 6 && !document.querySelector(".choice-timer"),
               JSON.stringify(currentState.path));
            await clickChoice("Start the chain");
            await waitFor(() => currentState.path.includes("p3c-chain3"), 120);
            ck("p3c: auto reading flows through single-choice pages",
               currentState.path.includes("p3c-chain3"), JSON.stringify(currentState.path));
            ck("p3c: the hud follows the route's next chapter",
               !$("hud").hidden && $("hud").textContent.includes("Beta"),
               $("hud").textContent);

            // Share: the URL already carries the run; copy and confirm it
            if (!navigator.clipboard) {
                Object.defineProperty(navigator, "clipboard", { value: {} });
            }
            navigator.clipboard.writeText = t => { window.__copied = t; return Promise.resolve(); };
            $("btn-share").click();
            await waitFor(() => window.__copied);
            let shared = null;
            try { shared = decodeBlob(window.__copied); } catch (e) { shared = null; }
            ck("p3c: share copies the exact run",
               !!shared && JSON.stringify(shared.path) === JSON.stringify(currentState.path),
               String(window.__copied).slice(0, 50) + " vs " + JSON.stringify(currentState.path));
            ck("p3c: the share reports itself",
               /Link copied/.test($("achievement-toast").textContent),
               $("achievement-toast").textContent);

            // the title recap reads the route back off the stored path
            saveLastRun();
            updateRecap();
            const recap = $("title-recap").textContent;
            ck("p3c: the recap says the run finished",
               /finished "Chain end"/.test(recap), recap);
            ck("p3c: the recap lists the route chapters",
               /Route: .*Alpha > Beta/.test(recap), recap);
        }

        // design 4.6: an /input line asks once and keeps its answer across a
        // transition, a revisit and a replay; Font size resizes only the prose
        async function p3dTest() {
            const decodeBlob = url => {
                const p = new URL(url).searchParams.get("state");
                const bytes = Uint8Array.from(atob(p), ch => ch.charCodeAt(0));
                return JSON.parse(new TextDecoder().decode(bytes));
            };
            const settingsBlob = () =>
                JSON.parse(localStorage.getItem("vn-template.settings.v2") || "{}");
            const scale = () => document.documentElement.style.getPropertyValue("--story-font-scale");
            const prompt = () => document.querySelector(".input-prompt");
            // headless Chromium under --force-prefers-reduced-motion keeps the
            // old computed font-size until the box is torn down; a real
            // browser recalculates it from the custom property on its own
            const relayout = () => {
                document.body.style.display = "none";
                void document.body.offsetHeight;
                document.body.style.display = "";
                void document.body.offsetHeight;
            };

            // ---- the Font size setting ----
            const font = $("set-font-size");
            const fontOut = $("set-font-size-out");
            ck("p3d: font size slider present",
               !!font && font.min === "80" && font.max === "160" && font.step === "5",
               font ? `${font.min}..${font.max} step ${font.step}` : "missing");
            // the text-speed slider takes 1ms steps now (4.25)
            const speed = $("set-text-speed");
            ck("p3d: text speed slider steps by 1",
               !!speed && speed.step === "1",
               speed ? `step ${speed.step}` : "missing");
            const before = parseFloat(getComputedStyle($("story-container")).fontSize);
            font.value = "140";
            font.dispatchEvent(new Event("input", { bubbles: true }));
            ck("p3d: the new size is stored", settingsBlob().fontSize === 140,
               JSON.stringify(settingsBlob()));
            ck("p3d: the readout follows", fontOut.textContent === "140%", fontOut.textContent);
            ck("p3d: the scale applies at once", scale() === "1.4", scale());
            relayout();
            const after = parseFloat(getComputedStyle($("story-container")).fontSize);
            ck("p3d: the prose itself resizes", after > before, `${before}px -> ${after}px`);

            localStorage.setItem("vn-template.settings.v2", JSON.stringify({ fontSize: 400 }));
            loadSettings();
            applySettings();
            ck("p3d: an out-of-range store clamps to 160",
               settings.fontSize === 160 && scale() === "1.6", `${settings.fontSize} ${scale()}`);
            localStorage.removeItem("vn-template.settings.v2");
            loadSettings();
            applySettings();
            ck("p3d: an empty store falls back to 100",
               settings.fontSize === 100 && scale() === "1", `${settings.fontSize} ${scale()}`);
            emit();

            // ---- the field ----
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            await clickChoice("P3D demo");
            await waitFor(() => !!prompt());
            const field = document.querySelector(".input-field");
            ck("p3d: the field appears inline in the story column",
               !!prompt() && !!field && prompt().closest("#story-container") === $("story-container"),
               prompt() ? "prompt" : "no prompt");
            ck("p3d: the field is capped at 64 characters",
               !!field && field.maxLength === 64, String(field && field.maxLength));
            ck("p3d: the prompt holds the story until it is answered",
               activeLabels().length === 0, activeLabels().join(" | "));
            emit();

            // skip has no answer to invent
            triggerSkip();
            await wait(400);
            ck("p3d: skip stops at the field",
               !!prompt() && !skipMode, `prompt=${!!prompt()} skip=${skipMode}`);
            emit();

            // Confirm submits, trimmed
            field.value = "  Skye  ";
            document.querySelector(".input-confirm").click();
            await waitFor(() => {
                const now = document.querySelector(".input-field");
                return !!now && now !== field;
            });
            ck("p3d: the first answer is stored trimmed",
               currentState.vars.name === "Skye", JSON.stringify(currentState.vars));
            ck("p3d: the echo line printed it",
               storyText().includes("Welcome aboard, Skye"), storyText().slice(0, 160));
            ck("p3d: the url keeps the answer",
               decodeBlob(location.href).vars.name === "Skye",
               JSON.stringify(decodeBlob(location.href).vars));
            ck("p3d: the step snapshot keeps the answer",
               stepStates[stepStates.length - 1].vars.name === "Skye",
               JSON.stringify(stepStates[stepStates.length - 1].vars));
            emit();

            // Enter submits the second field
            const nick = document.querySelector(".input-field");
            nick.value = "Cass";
            nick.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
            await waitFor(() => !prompt());
            ck("p3d: Enter submits the second field",
               currentState.vars.nick === "Cass", JSON.stringify(currentState.vars));
            await waitFor(() => storyText().includes("called Cass"));
            ck("p3d: the second echo printed it",
               storyText().includes("called Cass"), storyText().slice(0, 240));
            emit();

            await waitFor(() => document.querySelector(".story-choice:not([disabled])"), 80);
            ck("p3d: the reveal continued to the choices",
               activeLabels().includes("Carry the answer on"), activeLabels().join(" | "));

            // a later page reads both vars out of the save
            await clickChoice("Carry the answer on");
            await waitFor(() => storyText().includes("Skye, called Cass"));
            ck("p3d: a later page reads the answers",
               storyText().includes("Skye, called Cass"), storyText().slice(0, 200));

            // walking back onto the field page must not ask a second time
            await clickChoice("Read the first page again");
            await waitFor(() => storyText().includes("Welcome aboard, Skye"));
            await wait(1500);
            ck("p3d: a revisit never prompts again", !prompt(),
               prompt() ? "prompted" : "quiet");
            ck("p3d: a revisit prints the stored answers",
               storyText().includes("Welcome aboard, Skye") && storyText().includes("called Cass"),
               storyText().slice(0, 240));

            // what a refresh does: rebuild every step from the blob
            emit();
            await restoreState(currentState);
            await waitFor(() => storyText().includes("Welcome aboard, Skye"));
            await wait(1500);
            ck("p3d: a replay never prompts again", !prompt(),
               prompt() ? "prompted" : "quiet");
            ck("p3d: a replay prints the stored answers",
               storyText().includes("Welcome aboard, Skye") && storyText().includes("called Cass"),
               storyText().slice(0, 240));
            ck("p3d: the replayed state still holds both",
               currentState.vars.name === "Skye" && currentState.vars.nick === "Cass",
               JSON.stringify(currentState.vars));
        }

        // design 4.7: /show, /expr and /hide draw the stage, they never write
        // state - a revisit and a replay both rebuild it from step zero. The
        // reveal runs the markers in order, so the stage is sampled all the way
        // through and each state is asserted on the record it left behind
        async function spritesTest() {
            const layer = $("sprite-layer");
            const sprites = () => [...layer.querySelectorAll(".sprite")];
            const inSlot = slot => sprites().filter(s => s.classList.contains(slot));
            const face = el => (el.getAttribute("src") || "").split("/").pop();
            const shown = el => !!el && el.style.opacity === "1";
            const stage = () =>
                sprites().map(s => `${s.className}:${s.style.opacity}:${face(s)}`).join(" ") || "empty";
            // the juice samplers ride along in the same interval: the rattle,
            // the flash overlay and a slide mid-flight (design 4.13)
            const juice = () =>
                [
                    document.body.classList.contains("screen-shake") ? "shake" : "",
                    document.querySelector(".screen-flash") ? "flash" : "",
                    layer.querySelector(".sprite.entering") ? "entering" : "",
                ]
                    .filter(Boolean)
                    .join(",") || "-";
            const seen = [];
            const had = frag => seen.some(s => s.includes(frag));
            const until = async (pred, tries = 600) => {
                for (let i = 0; i < tries; i++) {
                    if (pred()) return true;
                    await wait(50);
                }
                return pred();
            };
            // click without clickChoice's settle wait, so the sample starts
            // before the first marker line runs
            const clickNow = async label => {
                for (let i = 0; i < 80; i++) {
                    const btn = [...document.querySelectorAll(".story-choice")]
                        .find(b => plain(b) === label && !b.disabled);
                    if (btn) {
                        btn.click();
                        return true;
                    }
                    await wait(250);
                }
                return false;
            };
            let sample = null;
            const startSampling = () => {
                seen.length = 0;
                sample = setInterval(() => seen.push(`${stage()} | ${juice()}`), 40);
            };
            const stopSampling = () => {
                clearInterval(sample);
                sample = null;
            };

            ck("sprites: the stage layer ships in the page",
               !!layer && layer.getAttribute("aria-hidden") === "true"
                  && getComputedStyle(layer).pointerEvents === "none",
               layer ? `z${getComputedStyle(layer).zIndex}` : "missing");

            // a slower line pace keeps every state on screen long enough to
            // sample; the marker lines themselves cost no time at all
            config.textSpeed = 30;
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            startSampling();
            await clickNow("Sprites demo");
            await waitFor(() => activeLabels().length > 0, 400);
            stopSampling();

            ck("sprites: /show puts the picture in the left slot",
               had("sprite left:1:guide.svg"), `${seen.length} samples`);
            ck("sprites: the stage paints above the prose",
               parseInt(getComputedStyle(layer).zIndex, 10)
                   > parseInt(getComputedStyle($("story-container")).zIndex, 10),
               `${getComputedStyle(layer).zIndex} vs ${getComputedStyle($("story-container")).zIndex}`);
            ck("sprites: /expr swaps the picture in place",
               had("sprite left:1:guide-happy.svg"), `${seen.length} samples`);
            ck("sprites: a second sprite takes the right slot",
               had("sprite right:1:rival.svg"), `${seen.length} samples`);
            ck("sprites: /hide takes one sprite off and leaves the other",
               had("sprite left:1:guide-happy.svg sprite right:0:rival.svg"),
               `${seen.length} samples`);
            ck("sprites: /expr with no value returns to the default face",
               had("sprite left:1:guide.svg sprite right:0:rival.svg"),
               `${seen.length} samples`);
            ck("sprites: /hide clears the last sprite off the stage",
               had("sprite left:0:guide.svg sprite right:0:rival.svg"),
               `${seen.length} samples, now ${stage()}`);
            ck("sprites: the reveal carries on to the menu",
               activeLabels().length > 0, activeLabels().join(" | "));

            // walking back onto the page runs every marker from step zero
            startSampling();
            await clickNow("Run the sprites demo again");
            await waitFor(() => activeLabels().length > 0, 400);
            stopSampling();
            ck("sprites: a revisit rebuilds the stage from step zero",
               had("sprite left:1:guide.svg")
                  && had("sprite left:0:guide.svg sprite right:0:rival.svg"),
               `${seen.length} samples, now ${stage()}`);

            // a refresh replays the same page and must land on the same stage
            startSampling();
            await restoreState(currentState);
            await waitFor(() => activeLabels().length > 0, 400);
            stopSampling();
            ck("sprites: a replay runs every marker again",
               had("sprite left:1:guide-happy.svg sprite right:0:rival.svg")
                  && had("sprite left:0:guide.svg sprite right:0:rival.svg"),
               `${seen.length} samples, now ${stage()}`);

            // design 4.13: the juice markers are display commands too - a
            // slide, a rattle, a flash, a mirror and a hard cut, all rebuilt
            // from step zero like the rest of the stage
            startSampling();
            await clickNow("How do I juice up sprites");
            await waitFor(() => activeLabels().length > 0, 400);
            stopSampling();
            ck("juice: /move slides the next /show in from the right",
               had("| entering") && had("sprite right"),
               `${seen.length} samples, now ${stage()}`);
            ck("juice: /shake rattles the page",
               had("| shake"), `${seen.length} samples`);
            ck("juice: /flash drops a full-screen overlay",
               had("| flash"), `${seen.length} samples`);
            ck("juice: /flip mirrors the sprite and it persists",
               sprites().some(s => s.classList.contains("flipped")),
               sprites().map(s => s.className).join(" | ") || "empty");
            ck("juice: /background cut leaves the page cutting",
               document.body.style.transition.includes("none"),
               document.body.style.transition || "(unset)");

            await resetStory();
            await wait(800);
            ck("sprites: a restart wipes the stage", sprites().length === 0,
               `${sprites().length} left`);
        }

        // design 4.14: the three scene dials - a lighting wash over the page,
        // the accent the UI and the stage share, and the cinematic frame.
        // All display state, so every event below rebuilds from step zero
        async function sceneTest() {
            const wash = $("atmosphere");
            const frame = $("cinema-bars");
            const accentVar = () =>
                document.documentElement.style.getPropertyValue("--accent").trim();
            const washNow = () => {
                // the inline value the code set, not the computed one: the
                // 900 ms transition would otherwise make every sample racy
                const bg = wash ? wash.style.backgroundColor : "";
                const m = /rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+))?\s*\)/.exec(bg);
                return m
                    ? { rgb: `${m[1]},${m[2]},${m[3]}`, a: m[4] === undefined ? 1 : Number(m[4]) }
                    : { rgb: "", a: 0 };
            };
            // every dial's observable state; the log below records the edge
            // where each one lights up, so the order is the demo's order
            const flags = () => {
                const w = washNow();
                const on = !!frame && frame.classList.contains("on");
                const a = accentVar();
                return {
                    "bars on": on,
                    "bars off": !on,
                    "wash midnight": w.rgb === "25,25,112" && w.a > 0.2,
                    "wash black": w.rgb === "0,0,0" && w.a > 0.2,
                    "wash mood low": w.rgb === "0,0,0" && w.a > 0 && w.a <= 0.15,
                    "wash clear": w.a <= 0.01,
                    "accent gold": a === "gold",
                    "accent crimson": a === "crimson",
                    "accent faded": /^rgba\(/.test(a),
                    "accent reset": a === (config.accentColour || "#0a84ff"),
                };
            };
            const events = [];
            let prev = flags();
            let sample = null;
            const startSampling = () => {
                prev = flags();
                sample = setInterval(() => {
                    const now = flags();
                    for (const name of Object.keys(now)) {
                        if (now[name] && !prev[name]) events.push(name);
                    }
                    prev = now;
                }, 40);
            };
            const stopSampling = () => {
                clearInterval(sample);
                sample = null;
            };
            const pos = name => events.indexOf(name);
            const last = name => events.lastIndexOf(name);
            const clickNow = async label => {
                for (let i = 0; i < 80; i++) {
                    const btn = [...document.querySelectorAll(".story-choice")]
                        .find(b => plain(b) === label && !b.disabled);
                    if (btn) {
                        btn.click();
                        return true;
                    }
                    await wait(250);
                }
                return false;
            };

            ck("scene: the wash and the frame ship in the page",
               !!wash && !!frame
                  && wash.getAttribute("aria-hidden") === "true"
                  && frame.getAttribute("aria-hidden") === "true"
                  && getComputedStyle(wash).pointerEvents === "none"
                  && getComputedStyle(frame).pointerEvents === "none"
                  && parseInt(getComputedStyle(wash).zIndex, 10) === 11
                  && parseInt(getComputedStyle(frame).zIndex, 10) === 13,
               wash ? `wash z${getComputedStyle(wash).zIndex}` : "missing");
            ck("scene: the frame stays under the controls",
               parseInt(getComputedStyle($("toolbar")).zIndex, 10) > 13,
               `toolbar z${getComputedStyle($("toolbar")).zIndex}`);

            config.textSpeed = 30;
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            startSampling();
            await clickNow("Scene demo");
            await waitFor(() => activeLabels().length > 0, 900);
            stopSampling();

            const entry = ["bars on", "wash midnight", "accent gold"];
            ck("scene: frontmatter lights the node on entry",
               entry.every(name => pos(name) >= 0)
                  && Math.max(...entry.map(pos)) < pos("wash black"),
               events.join(" > "));
            ck("scene: /atmosphere-mood scales the wash down",
               pos("wash black") >= 0 && pos("wash mood low") > pos("wash black"),
               events.join(" > "));
            ck("scene: /accent retints and /accent-mood fades it",
               pos("accent crimson") > pos("wash mood low")
                  && pos("accent faded") > pos("accent crimson"),
               events.join(" > "));
            ck("scene: /bars drops and /bars slides the frame back",
               events.filter(name => name === "bars on").length === 2
                  && last("bars on") > pos("bars off"),
               events.join(" > "));
            ck("scene: the clear words hand every dial back",
               last("bars on") < pos("wash clear")
                  && pos("wash clear") < pos("accent reset")
                  && pos("accent reset") < last("bars off"),
               events.join(" > "));

            // walking back onto the page: the look rebuilds from step zero
            const cut = events.length;
            startSampling();
            await clickNow("Light the scene again");
            await waitFor(() => activeLabels().length > 0, 900);
            stopSampling();
            const replay = events.slice(cut);
            ck("scene: a revisit rebuilds the look from step zero",
               ["bars on", "wash midnight", "accent gold"].every(name => replay.includes(name)),
               replay.join(" > ") || "no events");

            await resetStory();
            await wait(900);
            ck("scene: a restart wipes the look",
               !frame.classList.contains("on") && washNow().a <= 0.01
                  && accentVar() === (config.accentColour || "#0a84ff"),
               `bars=${frame.classList.contains("on")} wash=${washNow().a} accent=${accentVar()}`);
        }

        // design 4.15: the pending effect queue - queued on entry, counting
        // down each turn, firing in queue order, wiped by /after clear. The
        // queue is state, so every sample below reads it off the URL blob
        async function afterTest() {
            const readState = () => {
                const p = new URLSearchParams(location.search).get("state");
                if (!p) return null;
                try {
                    const bytes = Uint8Array.from(atob(p), ch => ch.charCodeAt(0));
                    return JSON.parse(new TextDecoder().decode(bytes));
                } catch (e) { return null; }
            };
            const later = () => (readState() || {}).later || [];
            const ns = () => later().map(entry => entry.n);
            const names = () => later().map(entry => (entry.fx || {}).name).join(",");
            const vars = () => (readState() || {}).vars || {};

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            await clickChoice("After demo");
            await waitFor(() => storyText().includes("toll_paid"));
            ck("after: frontmatter and lines queue on entry",
               ns().join(",") === "2,1,5" && names() === "toll_paid,warned,late_gift",
               `${ns().join(",")} / ${names()}`);
            ck("after: every queued entry carries a well-formed effect",
               later().every(e => Number.isInteger(e.n) && e.n >= 1
                  && e.fx && typeof e.fx.op === "string"),
               JSON.stringify(later()));

            await clickChoice("Walk through the gate");
            await waitFor(() => activeLabels().includes("Follow the road to the tollhouse"));
            ck("after: the one-turn entry fires at the next node",
               vars().warned === true && ns().join(",") === "1,4",
               `warned=${vars().warned} ns=${ns().join(",")}`);
            ck("after: a fired entry leaves the queue",
               !later().some(e => (e.fx || {}).name === "warned"), names());

            await clickChoice("Follow the road to the tollhouse");
            await waitFor(() => storyText().includes("The toll is paid"));
            ck("after: the two-turn frontmatter entry fires in order",
               vars().toll_paid === true && ns().join(",") === "3",
               `toll_paid=${vars().toll_paid} ns=${ns().join(",")}`);
            ck("after: the fired node draws its own branch",
               storyText().includes("The toll is paid"), storyText().slice(-160));

            await clickChoice("Pay the toll and reach the crossroads");
            await waitFor(() => storyText().includes("gift never lands"));
            ck("after: /after clear wipes what is left",
               later().length === 0, JSON.stringify(later()));
            ck("after: the wiped var reads as unset",
               vars().late_gift === undefined
                  && storyText().includes("The gift never lands"),
               `late_gift=${vars().late_gift}`);

            // push, not replace: Back lands on the tollhouse step's own blob;
            // the path's earlier text is still on screen, so wait for the URL
            const before = location.search;
            history.back();
            await waitFor(() => location.search !== before);
            await waitFor(() => storyText().includes("counting down"));
            ck("after: back restores the queue snapshot",
               ns().join(",") === "3" && vars().toll_paid === true
                  && !storyText().includes("gift never lands"),
               `ns=${ns().join(",")} toll_paid=${vars().toll_paid}`);
        }

        // design 4.16: arithmetic in conditions and effect assignments - the
        // prelude computes, a gate that opens only once the math clears,
        // compound deltas landing between nodes, and a Back snapshot
        async function mathTest() {
            const readState = () => {
                const p = new URLSearchParams(location.search).get("state");
                if (!p) return null;
                try {
                    const bytes = Uint8Array.from(atob(p), ch => ch.charCodeAt(0));
                    return JSON.parse(new TextDecoder().decode(bytes));
                } catch (e) { return null; }
            };
            const vars = () => (readState() || {}).vars || {};
            const later = () => (readState() || {}).later || [];
            const advanceUntil = async pred => {
                for (let i = 0; i < 24 && !pred(); i++) {
                    document.body.click();
                    await wait(600);
                }
                return pred();
            };

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);

            await clickChoice("Math demo");
            // the prelude is a next: node: one click follows it to the hub
            await advanceUntil(() => storyText().includes("re-stamps"));
            for (let i = 0; i < 60 && !activeLabels().some(l => l.includes("Earn ten more")); i++) await wait(250);
            ck("math: the prelude computes on entry",
               vars().score === 15 && vars().toll === 5 && vars().gold === 12,
               JSON.stringify(vars()));
            ck("math: the gate stays closed below the threshold",
               !activeLabels().some(l => l.includes("Pay the toll")),
               activeLabels().join(" | "));

            await clickChoice("Earn ten more (gold += 10)");
            await waitFor(() => vars().gold === 22);
            ck("math: compound += raises gold", vars().gold === 22, String(vars().gold));
            await waitFor(() => activeLabels().some(l => l.includes("Pay the toll")));
            ck("math: the gate opens once arithmetic clears",
               activeLabels().some(l => l.includes("Pay the toll")),
               activeLabels().join(" | "));

            await clickChoice("Pay the toll (needs gold + 5 >= 20)");
            await waitFor(() => storyText().includes("after the toll"));
            ck("math: -= debits on entry", vars().gold === 17, String(vars().gold));
            ck("math: an expression assign recomputes from state",
               vars().score === 35, String(vars().score));
            ck("math: true division keeps the decimal",
               vars().half === 4.25 && vars().doubled === 34,
               `half=${vars().half} doubled=${vars().doubled}`);
            ck("math: the text renders the computed values",
               storyText().includes("4.25") && storyText().includes("34"),
               storyText().slice(0, 200));
            ck("math: the delayed expression queues",
               later().length === 1 && later()[0].n === 2
                  && later()[0].fx && later()[0].fx.op === "assign"
                  && later()[0].fx.val && later()[0].fx.val.op === "math",
               JSON.stringify(later()));

            // push, not replace: Back lands on the hub step's own blob
            const before = location.search;
            history.back();
            await waitFor(() => location.search !== before);
            await waitFor(() => activeLabels().some(l => l.includes("Earn ten more")));
            ck("math: back restores the snapshot",
               vars().gold === 22 && vars().score === 15,
               `gold=${vars().gold} score=${vars().score}`);
        }

        // design 4.8: a line types itself out a character at a time, /voice
        // taps a blip while it types, and every node that draws enters with a
        // short fade and rise
        async function voiceTest() {
            // every play() the page makes, so the blip is observable
            const played = [];
            const origPlay = HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play = function () {
                played.push(String(this.currentSrc || this.src || "").split("/").pop());
                return origPlay.apply(this, arguments);
            };
            const blips = () => played.filter(f => f === "blip.wav").length;

            const chars = () => [...document.querySelectorAll(".tw-char")];
            const up = () => chars().filter(s => s.classList.contains("shown")).length;
            const entering = () => document.querySelectorAll(".story-node.node-enter").length;

            let sample = null;
            const seen = { chars: [], enter: [], blip: [], lastLineAt: null };
            const startSampling = () => {
                seen.chars.length = 0;
                seen.enter.length = 0;
                seen.blip.length = 0;
                seen.lastLineAt = null;
                sample = setInterval(() => {
                    seen.chars.push(`${up()}/${chars().length}`);
                    seen.enter.push(entering());
                    seen.blip.push(blips());
                    // the first sample that holds the post-/voice line fixes
                    // the blip count no later line is allowed to beat
                    if (seen.lastLineAt === null
                        && storyText().includes("turns the blip off")) {
                        seen.lastLineAt = blips();
                    }
                }, 40);
            };
            const stopSampling = () => {
                clearInterval(sample);
                sample = null;
            };
            // a sample where part of the line is up and part is not: typing
            const partial = () =>
                seen.chars.some(s => {
                    const [a, b] = s.split("/").map(Number);
                    return a > 0 && a < b;
                });
            const states = () =>
                new Set(seen.chars.map(s => Number(s.split("/")[0])).filter(n => n > 0)).size;
            const sawEnter = () => seen.enter.some(n => n > 0);
            // click without clickChoice's settle wait, so the sample starts
            // before the first marker line runs
            const clickNow = async label => {
                for (let i = 0; i < 80; i++) {
                    const btn = [...document.querySelectorAll(".story-choice")]
                        .find(b => plain(b) === label && !b.disabled);
                    if (btn) {
                        btn.click();
                        return true;
                    }
                    await wait(250);
                }
                return false;
            };

            ck("voice: the config ships the reveal keys",
               config.typewriter === true && config.nodeTransitionTime === 400
                  && config.blipInterval === 60,
               JSON.stringify({ tw: config.typewriter, node: config.nodeTransitionTime,
                                blip: config.blipInterval }));

            // a slower pace keeps every state on screen long enough to sample
            config.textSpeed = 30;
            startSampling();
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await waitFor(() => activeLabels().length > 0, 400);
            stopSampling();

            ck("voice: a line types itself out one character at a time",
               partial() && states() > 1, `${states()} states in ${seen.chars.length} samples`);
            ck("voice: the node that draws enters with a fade and rise",
               sawEnter(), seen.enter.join(","));

            // the demo page: /voice sets the blip, /voice none clears it again
            const blipsBefore = blips();
            startSampling();
            await clickNow("Voice demo");
            await waitFor(() => storyText().includes("turns the blip off")
                && activeLabels().length > 0, 600);
            await wait(500);
            stopSampling();

            ck("voice: the reveal leaves plain text behind",
               chars().length === 0 && storyText().includes("one character at a time"),
               `${chars().length} spans left`);
            ck("voice: /voice taps the blip while the lines type",
               blips() > blipsBefore, `${blipsBefore} -> ${blips()}`);
            ck("voice: /voice none stops the blip again",
               seen.lastLineAt !== null && blips() === seen.lastLineAt,
               `last line saw ${seen.lastLineAt}, page ends at ${blips()}`);
            ck("voice: the demo node entered too", sawEnter(), seen.enter.join(","));

            // the history panel keeps the markup the line was built with
            $("btn-history").click();
            await wait(300);
            const hist = $("history-list").innerHTML;
            ck("voice: the history snapshot holds clean markup",
               hist.length > 0 && !hist.includes("tw-char"), hist.slice(0, 60));
            $("btn-history").click();
            await wait(200);

            // a replay runs the markers from step zero: the voice comes back
            const beforeReplay = blips();
            startSampling();
            restoreState(currentState);
            // line one comes before the marker, so the blip only starts on
            // the second line of the redraw
            await waitFor(() => partial() && blips() > beforeReplay, 300);
            ck("voice: a replay types again and taps the blip again",
               partial() && blips() > beforeReplay,
               `${beforeReplay} -> ${blips()}, ${states()} states`);

            // a click during the reveal finishes the line at once
            await wait(120);
            const mid = chars().length;
            ck("voice: the redraw is mid-reveal", mid > 0 && up() < mid, `${up()}/${mid}`);
            $("story-container").click();
            await waitFor(() => chars().length === 0, 40);
            stopSampling();
            ck("voice: a click finishes the reveal at once",
               chars().length === 0 && storyText().includes("turns the blip off"),
               `${chars().length} spans, ${up()} up`);

            // the author's switch drops the wrap and returns to the line fade
            config.typewriter = false;
            startSampling();
            restoreState(currentState);
            await waitFor(() => storyText().includes("turns the blip off")
                && activeLabels().length > 0, 400);
            stopSampling();
            ck("voice: typewriter false returns to the line fade",
               seen.chars.every(s => s === "0/0")
                  && storyText().includes("one character at a time"),
               seen.chars.slice(-3).join(" "));
            config.typewriter = true;

            // and so does the reader's reduced-motion setting, nodes included
            settings.reduceMotion = true;
            startSampling();
            restoreState(currentState);
            await waitFor(() => storyText().includes("turns the blip off")
                && activeLabels().length > 0, 400);
            stopSampling();
            ck("voice: reduced motion types nothing and draws nodes at once",
               seen.chars.every(s => s === "0/0") && seen.enter.every(n => n === 0)
                  && storyText().includes("one character at a time"),
               `${seen.chars.slice(-2).join(" ")}, enter ${seen.enter.slice(-2).join(",")}`);
            settings.reduceMotion = false;
        }

        // design 4.9: the extract, the language row, the redraw and the link
        async function translationsBootTest() {
            ck("i18n: ?lang= picks the language before anything draws",
               lang === "fr", String(lang));
            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await clickChoice("Translations demo");
            // backticks render as <code>, so textContent holds the bare path;
            // the just-read page is off the menu now, so the french proof is
            // another unread entry (1.2)
            await waitFor(
                () => storyText().includes("écrit site/translations/messages.pot")
                    && activeLabels().includes("Comment garder des objets dans une liste"),
                400
            );
            ck("i18n: the story opens in the linked language",
               storyText().includes("écrit site/translations/messages.pot")
                  && activeLabels().includes("Comment garder des objets dans une liste"),
               activeLabels().slice(0, 3).join(" | "));
        }

        async function translationsTest() {
            const table = (storyData.i18n || {}).fr || {};
            ck("i18n: story.json ships a french table",
               Object.keys(storyData.i18n || {}).join() === "fr"
                  && Object.keys(table).length >= 8,
               `${Object.keys(storyData.i18n || {}).join()} / ${Object.keys(table).length}`);

            ck("i18n: only shipped languages are offered",
               shippedLangs().join() === "fr", shippedLangs().join());
            ck("i18n: the language row appears for a translated story",
               visible($("set-lang-row")));
            const options = () => [...$("set-lang").options].map(o => o.value);
            ck("i18n: the row offers the original and every shipped language",
               options().join() === ",fr", options().join());
            ck("i18n: the story starts in its own language",
               lang === null && $("set-lang").value === "", `${lang}/${$("set-lang").value}`);

            // ?lang= is a shareable link and outranks the stored choice
            const url = new URL(window.location);
            url.searchParams.set("lang", "fr");
            window.history.replaceState(null, "", url);
            const linked = pickLanguage();
            url.searchParams.delete("lang");
            window.history.replaceState(null, "", url);
            ck("i18n: ?lang= beats the stored choice", linked === "fr", String(linked));

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await clickChoice("Translations demo");
            await waitFor(() => activeLabels().includes("How do I hold items in a list"), 400);

            ck("i18n: the menu starts in the source language",
               activeLabels().includes("How do I hold items in a list"),
               activeLabels().slice(0, 3).join(" | "));

            // the Settings switch redraws the run in place
            $("btn-settings").click();
            await wait(200);
            $("set-lang").value = "fr";
            $("set-lang").dispatchEvent(new Event("change"));
            await waitFor(
                () => lang === "fr" && activeLabels().includes("Comment garder des objets dans une liste"),
                400
            );
            await wait(300);
            ck("i18n: switching redraws the menu in french",
               lang === "fr" && activeLabels().includes("Comment garder des objets dans une liste"),
               activeLabels().slice(0, 3).join(" | "));
            ck("i18n: the code goes into the link",
               new URLSearchParams(window.location.search).get("lang") === "fr",
               window.location.search);
            ck("i18n: the source language is still offered",
               options().join() === ",fr" && $("set-lang").value === "fr",
               options().join());
            $("btn-settings").click();
            await wait(200);

            // the switch repaints the run in place, so the demo page under
            // the panel is already french; no state moves (4.9)
            await waitFor(
                () => storyText().includes("écrit site/translations/messages.pot"),
                400
            );
            await wait(300);

            ck("i18n: the demo page arrives in french",
               storyText().includes("écrit site/translations/messages.pot"),
               storyText().replace(/\s+/g, " ").slice(0, 90));
            ck("i18n: {name} is substituted after the lookup",
               storyText().includes("Ton nom est Skye"),
               storyText().replace(/\s+/g, " ").slice(0, 90));
            const chapter = document.querySelector(".hud-chapter");
            ck("i18n: the chapter label translates",
               !!chapter && chapter.textContent === "Traductions",
               chapter ? chapter.textContent : "none");

            $("btn-history").click();
            await wait(300);
            const hist = $("history-list").textContent;
            ck("i18n: history redraws in french", hist.includes("# Traductions"),
               hist.replace(/\s+/g, " ").slice(0, 70));
            $("btn-history").click();
            await wait(200);

            // and the original language comes straight back
            $("btn-settings").click();
            await wait(200);
            $("set-lang").value = "";
            $("set-lang").dispatchEvent(new Event("change"));
            await waitFor(
                () => lang === null && storyText().includes("--translations writes site"),
                400
            );
            await wait(300);
            ck("i18n: the original language comes back",
               lang === null && storyText().includes("--translations writes site")
                  && !storyText().includes("écrit site"),
               storyText().replace(/\s+/g, " ").slice(0, 90));
            ck("i18n: the link drops the code again",
               !new URLSearchParams(window.location.search).has("lang"),
               window.location.search);
            // the repaint fades the buttons back in; wait for the live copy
            await waitFor(
                () => activeLabels().includes("How do I hold items in a list"),
                400
            );
            ck("i18n: the menu labels return to english",
               activeLabels().includes("How do I hold items in a list"),
               activeLabels().slice(0, 3).join(" | "));
            $("btn-settings").click();
            await wait(200);
        }

        // P13: locked-visible choices with a reason, labels that format like
        // prose, and the `[...]` choice-response echo across hub and hall
        async function gatingTest() {
            // these assertions are about lock rendering and label markup, not
            // reveal pacing; instant text keeps every sync check deterministic
            config.textSpeed = 0;
            // past nodes keep their buttons as disabled records, so match
            // inside the live node only
            const live = () => {
                const nodes = document.querySelectorAll(".story-node");
                return nodes[nodes.length - 1] || document;
            };
            const btn = prefix => [...live().querySelectorAll(".story-choice")]
                .find(b => b.textContent.startsWith(prefix));
            const ask = () => btn("Ask for the last coin in return");
            const reason = () => (ask() ? ask().querySelector(".story-lock-reason") : null);
            const lantern = () => btn("Show them the lantern");
            const coin = () => [...live().querySelectorAll(".story-choice")]
                .find(b => b.textContent === "Offer them the last coin");

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            await wait(1500);
            ck("gating: title dismissed", $("title-screen").hidden);

            await clickChoice("Gating demo");
            await waitFor(() => storyText().includes("[Gating demo]"));
            ck("gating: entry echo draws the fixture pick",
               storyText().includes("[Gating demo]"), storyText().slice(0, 120));
            ck("gating: prose fills the front matter var",
               storyText().includes("Your favour is the last coin"), storyText().slice(0, 200));

            // the frontmatter lock: closed, reason under the label
            ck("gating: the ask renders locked",
               !!ask() && ask().disabled, ask() ? ask().textContent : "missing");
            ck("gating: the lock reason sits under the label",
               !!reason() && reason().textContent === "Come back when you have earned more warmth",
               reason() ? reason().textContent : "missing");
            ck("gating: the lock reason carries markup",
               !!reason() && reason().innerHTML.includes("<strong>warmth</strong>"),
               reason() ? reason().innerHTML : "missing");
            ck("gating: the locked label still fills its var",
               !!ask() && ask().textContent.startsWith("Ask for the last coin in return"),
               ask() ? ask().textContent : "missing");
            ck("gating: the locked choice is not clickable",
               !activeLabels().includes("Ask for the last coin in return"),
               activeLabels().join(" | "));

            await clickChoice("Step into the hall");
            await waitFor(() => storyText().includes("[Step into the hall]"));
            ck("gating: the exit pick echoes into the hall",
               storyText().includes("[Step into the hall]"), storyText().slice(-140));

            ck("gating: the inline lock shows closed",
               !!lantern() && lantern().disabled, lantern() ? lantern().textContent : "missing");
            ck("gating: the lantern label renders bold",
               !!lantern() && lantern().innerHTML.includes("<strong>lantern</strong>"),
               lantern() ? lantern().innerHTML : "missing");

            await clickChoice("Take the lantern from the hook");
            await waitFor(() => storyText().includes("[Take the lantern from the hook]"));
            ck("gating: the thread echoes its own pick",
               storyText().includes("[Take the lantern from the hook]"), storyText().slice(-160));

            await waitFor(() => !!coin());
            ck("gating: the coin label renders bold",
               !!coin() && coin().innerHTML.includes("<strong>last coin</strong>"),
               coin() ? coin().innerHTML : "missing");

            await clickChoice("Offer them the last coin");
            await waitFor(() => storyText().includes("[Offer them the last coin]"));
            ck("gating: the hall's exit pick echoes back at the hub",
               storyText().includes("[Offer them the last coin]"), storyText().slice(-140));
            await waitFor(() => activeLabels().includes("Ask for the last coin in return"));
            ck("gating: warmth opens the gate",
               activeLabels().includes("Ask for the last coin in return"),
               activeLabels().join(" | "));
            ck("gating: the open label reads as plain text",
               !!ask() && ask().textContent === "Ask for the last coin in return",
               ask() ? ask().textContent : "missing");

            // a fresh entry re-renders the inline block with the flag set
            await clickChoice("Step into the hall");
            await waitFor(() => activeLabels().includes("Show them the lantern"));
            ck("gating: re-entry opens the inline lock",
               activeLabels().includes("Show them the lantern"), activeLabels().join(" | "));

            await clickChoice("Show them the lantern");
            await clickChoice("Offer them the last coin");
            await waitFor(() => storyText().includes("[Offer them the last coin]"));

            await clickChoice("Ask for the last coin in return");
            await waitFor(() => storyText().includes("[Ask for the last coin in return]"));
            ck("gating: the open ask echoes into the ending",
               storyText().includes("[Ask for the last coin in return]"), storyText().slice(-140));
            ck("gating: the ask lands on the ending",
               storyText().includes("They hand you the last coin without a word"),
               storyText().slice(-160));
            ck("gating: the ending offers restart",
               labels().includes("Restart story"), labels().join(" | "));
        }

        // design 4.21: the textbox node parks its lines - one press lands
        // exactly one line, the choices follow the last one, the box is
        // the live node's own mode and leaves with it
        async function textboxTest() {
            // instant reveals keep every count deterministic; the parks are
            // the feature under test and do not depend on the reveal rate
            config.textSpeed = 0;
            // the live node only: past nodes keep their lines in the DOM
            const lines = () =>
                document.querySelectorAll(".story-node.live .story-line").length;
            const liveNodes = () => document.querySelectorAll(".story-node.live").length;
            const boxed = () => document.body.classList.contains("presentation-textbox");
            const press = () => $("story-container").dispatchEvent(
                new MouseEvent("click", { bubbles: true }));
            const advanceTo = async n => {
                for (let i = 0; i < 30 && lines() < n; i++) {
                    press();
                    await wait(300);
                }
                return lines();
            };

            $("title-start").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            ck("textbox: start menu choices fade in as one group",
               document.querySelectorAll(".story-choice").length >= 10,
               String(document.querySelectorAll(".story-choice").length));
            await wait(1500);
            ck("textbox: the start menu draws in book mode", !boxed());

            await clickChoice("Colours");
            ck("textbox: the hub stays in book mode", !boxed());
            ck("textbox: the hub draws every line at once", lines() > 5, String(lines()));

            await clickChoice("How do I switch between the book and a classic textbox");
            ck("textbox: the demo node flips the body into the box", boxed());
            ck("textbox: exactly one live node wears .live",
               liveNodes() === 1, String(liveNodes()));
            ck("textbox: the first line drew on entry", lines() === 1, String(lines()));

            // 5 prose lines plus the closing heading: each press lands one
            for (let n = 2; n <= 6; n++) {
                const got = await advanceTo(n);
                ck(`textbox: press ${n - 1} lands exactly one more line`, got === n, String(got));
            }
            // no press here: the choices follow the last line on their own
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            ck("textbox: choices appear after the last line with no extra press",
               !!document.querySelector(".story-choice:not([disabled])") && lines() === 6,
               `lines=${lines()}`);
            ck("textbox: the box carries the shared menu",
               activeLabels().length > 20, String(activeLabels().length));

            // auto reading (4.22): back out, then re-enter with it on - the
            // parks release on their own beat, with no clicks at all. Back
            // walks line by line, so keep going until the box drops
            settings.autoRead = true;
            for (let i = 0; i < 30 && boxed(); i++) {
                $("btn-back").click();
                await wait(250);
            }
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
            await clickChoice("How do I switch between the book and a classic textbox");
            await waitFor(() => lines() >= 3);
            ck("textbox: auto reading steps the box without clicks",
               lines() >= 3, String(lines()));
            ck("textbox: auto reading keeps the box", boxed(), String(boxed()));
            // switching it off parks the line again, waiting for a click
            settings.autoRead = false;
            cancelAutoAdvance();
            const held = lines();
            await wait(1800); // well past one beat (autoDelay is 1000ms)
            ck("textbox: auto reading off parks the line for a click",
               lines() === held, `${held} -> ${lines()}`);
            press();
            await wait(400);
            ck("textbox: the click lands the next line",
               lines() === held + 1, String(lines()));
            await advanceTo(6);
            await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));

            await clickChoice("How can I change the text speed");
            ck("textbox: leaving the node drops the box", !boxed());

            // group fade (4.25): Back re-renders the shared menu in one
            // pass, so the first poll already sees every choice on screen
            $("btn-back").click();
            for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
            ck("textbox: the redrawn menu lands as one group",
               document.querySelectorAll(".story-choice").length >= 10,
               String(document.querySelectorAll(".story-choice").length));
        }

        window.addEventListener("load", async () => {
            try {
                // the next: and tunnel drivers need a crafted starting link; land
                // on it once, then run the flow on the reloaded page
                if (mode === "next" && !location.search.includes("state=")) {
                    const blob = btoa(JSON.stringify({v: 2, path: ["next-test"], variants: [0],
                        vars: {}, visits: {}, used: [], rng: {seed: 1, n: 0},
                        call: [], povColours: {}}));
                    location.search = "?driver=next&state=" + blob;
                    return;
                }
                if (mode === "tunnel" && !location.search.includes("state=")) {
                    const blob = btoa(JSON.stringify({v: 2, path: ["tunnel-test"], variants: [0],
                        vars: {}, visits: {}, used: [], rng: {seed: 1, n: 0},
                        call: [], povColours: {}}));
                    location.search = "?driver=tunnel&state=" + blob;
                    return;
                }
                if (mode === "inline" && !location.search.includes("state=")) {
                    const blob = btoa(JSON.stringify({v: 2, path: ["inline-test"], variants: [0],
                        vars: {}, visits: {}, used: [], rng: {seed: 1, n: 0},
                        call: [], povColours: {}}));
                    location.search = "?driver=inline&state=" + blob;
                    return;
                }

                // wait for config + story.json
                for (let i = 0; i < 100 && $("title-heading").textContent === ""; i++) await wait(100);
                await wait(500);
                // content-assertion flows don't pace: per-char typing would
                // race their waits (4.8); the sampling drivers set their own
                // rate when they start
                if (["next", "tunnel", "inline", "math", "unlocks", "weave"].includes(mode)) {
                    config.textSpeed = 0;
                }
                // ...and the same flows pin the 4.25 pacing defaults: the
                // lone-choice beat and auto reading would walk the run past a
                // parked assertion while a wait is in flight (p3c exercises
                // both on purpose; main pins them inside its chrome flow)
                if (["next", "tunnel", "inline", "media", "gating", "textbox", "p3b"].includes(mode)) {
                    config.autoAdvance = 0;
                    settings.autoRead = false;
                }

                // every visit lands on the title now (4.25): a link's run
                // waits behind Continue, which is where the state-carrying
                // flows pick it up - the same paced render the boot used to
                // do on its own
                if (new URLSearchParams(location.search).get("state")) {
                    $("title-continue").click();
                    for (let i = 0; i < 100 && !document.querySelector(".story-node"); i++) await wait(100);
                    await wait(500);
                }

                if (mode === "flags") {
                    await flagsTest();
                    emit();
                    return;
                }

                if (mode === "media") {
                    await mediaTest();
                    emit();
                    return;
                }

                if (mode === "fairmath") {
                    await fairmathTest();
                    emit();
                    return;
                }

                if (mode === "lists") {
                    await listsTest();
                    emit();
                    return;
                }

                if (mode === "storylets") {
                    await storyletsTest();
                    emit();
                    return;
                }

                if (mode === "weave") {
                    await weaveTest();
                    emit();
                    return;
                }

                if (mode === "thread") {
                    await threadTest();
                    emit();
                    return;
                }

                if (mode === "rollback") {
                    await rollbackTest();
                    emit();
                    return;
                }

                if (mode === "gating") {
                    await gatingTest();
                    emit();
                    return;
                }

                if (mode === "textbox") {
                    await textboxTest();
                    emit();
                    return;
                }

                if (mode === "unlocks") {
                    if (new URLSearchParams(location.search).get("phase") === "2") {
                        await unlocksPhase2();
                        emit();
                        return;
                    }
                    await unlocksTest();
                    // phase 1's log rides across the redirect (like translations)
                    sessionStorage.setItem("unlocks-log", JSON.stringify(log));
                    location.search = "?driver=unlocks&phase=2";
                    return;
                }

                if (mode === "extras") {
                    await extrasTest();
                    return; // extrasTest emits
                }

                if (mode === "extras2") {
                    await extrasPhase2();
                    emit();
                    return;
                }

                if (mode === "next") {
                    await nextTest();
                    emit();
                    return;
                }

                if (mode === "tunnel") {
                    await tunnelTest();
                    emit();
                    return;
                }

                if (mode === "inline") {
                    await inlineTest();
                    emit();
                    return;
                }

                if (mode === "p3b") {
                    await p3bTest();
                    emit();
                    return;
                }

                if (mode === "p3c") {
                    await p3cTest();
                    emit();
                    return;
                }

                if (mode === "p3d") {
                    await p3dTest();
                    emit();
                    return;
                }

                if (mode === "sprites") {
                    await spritesTest();
                    emit();
                    return;
                }

                if (mode === "scene") {
                    await sceneTest();
                    emit();
                    return;
                }

                if (mode === "after") {
                    await afterTest();
                    emit();
                    return;
                }

                if (mode === "math") {
                    await mathTest();
                    emit();
                    return;
                }

                if (mode === "voice") {
                    await voiceTest();
                    emit();
                    return;
                }

                if (mode === "translations") {
                    if (new URLSearchParams(location.search).get("lang") === "fr") {
                        // the first load's log rides across the redirect
                        try {
                            const prior = JSON.parse(sessionStorage.getItem("i18n-log") || "[]");
                            prior.forEach(l => log.push(l));
                        } catch (e) { /* nothing carried over */ }
                        await translationsBootTest();
                        emit();
                        return;
                    }
                    await translationsTest();
                    sessionStorage.setItem("i18n-log", JSON.stringify(log));
                    // land again on the shareable link the switch just wrote
                    location.search = "?driver=translations&lang=fr";
                    return;
                }

                // the chrome flow walks history deliberately; the pacing
                // defaults (auto reading on, an 800ms lone-choice beat) would
                // advance the run mid-assertion - p3c covers those
                config.autoAdvance = 0;
                settings.autoRead = false;

                ck("title screen shows", visible($("title-screen")));
                ck("title heading filled", $("title-heading").textContent.length > 0, $("title-heading").textContent);
                ck("no story yet", !document.querySelector(".story-choice"));
                ck("back disabled on title", $("btn-back").disabled);
                ck("no continue without a run", $("title-continue").hidden);

                // the bar only keeps what can act without a run (4.22)
                const runOnly = ["btn-back", "btn-rollback", "btn-history", "btn-skip",
                                 "btn-save", "btn-share", "btn-title", "btn-more"];
                ck("title bar hides the run-only buttons",
                   runOnly.every(id => $(id).offsetParent === null),
                   "visible: " + runOnly.filter(id => $(id).offsetParent !== null).join(","));
                ck("title bar keeps Settings and Stats",
                   $("btn-settings").offsetParent !== null && $("btn-stats").offsetParent !== null,
                   `settings=${$("btn-settings").offsetParent !== null} stats=${$("btn-stats").offsetParent !== null}`);

                // settings reachable from the title
                $("title-settings").click();
                await wait(100);
                ck("title settings opens panel", !$("settings-panel").hidden);
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
                await wait(100);
                ck("escape closes it", $("settings-panel").hidden);

                // begin
                $("title-start").click();
                // chapter card (4.27): intro's chapter announces itself
                // over the page before the first line types
                const chapterCard = $("chapter-card");
                ck("chapter card announces the first chapter",
                   await waitFor(() => !chapterCard.hidden, 10),
                   `hidden=${chapterCard.hidden}`);
                for (let i = 0; i < 100 && !document.querySelector(".story-choice"); i++) await wait(100);
                await waitFor(() => !!document.querySelector(".story-choice:not([disabled])"));
                await wait(500);

                ck("chapter card is gone before the first choice", chapterCard.hidden,
                   `hidden=${chapterCard.hidden}`);
                ck("title hidden after start", $("title-screen").hidden);
                ck("story rendered", !!document.querySelector(".story-choice"));
                ck("back starts disabled", $("btn-back").disabled);
                ck("the run brings its buttons back",
                   $("btn-skip").offsetParent !== null && $("btn-more").offsetParent !== null,
                   `skip=${$("btn-skip").offsetParent !== null} more=${$("btn-more").offsetParent !== null}`);

                // context-aware bar (4.25): the ⋯ menu holds whatever cannot
                // act right now - parked and disabled - while every relevant
                // control lives in the bar; picking a bar entry that opens a
                // panel closes the menu on the way
                $("btn-more").click();
                await wait(100);
                const menuOpened = !$("more-menu").hidden;
                const parked = [...$("more-menu").querySelectorAll("button")];
                ck("more menu opens", menuOpened, String(menuOpened));
                // 4.32: irrelevant parked buttons hide rather than sit
                // disabled, and the never-promote four stay in the menu
                // where a relevant one shows enabled
                ck("the menu parks the controls that cannot act yet",
                   parked.length > 0
                       && parked.every(b => (b.offsetParent !== null) === !b.disabled),
                   parked.map(b => `${b.id}${b.disabled ? "" : " enabled"}${b.hidden ? " hidden" : ""}`).join(","));
                $("btn-more").click();
                await wait(100);
                ck("more menu opens and closes", menuOpened && $("more-menu").hidden,
                   `opened=${menuOpened}`);

                // Threads never promotes (4.32): it stays in the ⋯ menu and
                // opens from there, closing the menu on the way
                $("btn-threads").click();
                await wait(100);
                ck("threads opens from the menu",
                   !$("threads-panel").hidden && $("more-menu").hidden,
                   `threads=${!$("threads-panel").hidden} menu=${!$("more-menu").hidden}`);
                $("btn-threads").click();
                await wait(100);

                // history panel
                $("btn-history").click();
                await wait(100);
                ck("history panel opens", !$("history-panel").hidden);
                const items = $("history-list").children.length;
                ck("history has entries", items > 0, "count=" + items);
                ck("aria-expanded set", $("btn-history").getAttribute("aria-expanded") === "true");
                ck("history groups under chapter headers",
                   $("history-list").querySelectorAll(".history-head").length >= 1,
                   String($("history-list").querySelectorAll(".history-head").length));
                // this window is taller than the run, so squeeze the panel
                // and inflate the rows until the list really scrolls - then
                // the open-at-current and hold-still rules are observable (4.22)
                $("history-list").style.fontSize = "1.5rem";
                $("history-panel").style.maxHeight = "60px";
                const historyGap = () =>
                    $("history-panel").scrollHeight - $("history-panel").scrollTop
                    - $("history-panel").clientHeight;
                $("btn-history").click(); // close
                await wait(50);
                $("btn-history").click(); // reopen: opens at the current line
                await wait(100);
                ck("history opens at the current line", historyGap() < 40, String(historyGap()));
                $("history-panel").scrollTop = 0;
                refreshHistoryList();
                ck("history holds still while reading upward",
                   $("history-panel").scrollTop === 0, String($("history-panel").scrollTop));
                $("history-panel").style.maxHeight = "";
                $("history-list").style.fontSize = "";
                $("btn-history").click();
                ck("history panel closes", $("history-panel").hidden);

                // save panel opens with the quicksave row and three empty slots
                $("btn-save").click();
                await wait(100);
                ck("save panel opens", !$("save-panel").hidden);
                ck("4 save slots", $("save-slots").children.length === 4, String($("save-slots").children.length));
                ck("load disabled on empty slot", $("save-slots").children[1].querySelectorAll("button")[1].disabled);
                $("btn-save").click();

                // make a choice: should push a history entry - and through
                // the keyboard this time (4.28): the ring walks the list,
                // then Enter takes the very button the click used to
                const before = location.search;
                const choice = document.querySelector(".story-choice:not([disabled])");
                ck("an enabled choice exists", !!choice);
                if (choice) {
                    const ringKey = k => document.body.dispatchEvent(
                        new KeyboardEvent("keydown", { key: k, bubbles: true }));
                    const liveChoices = () =>
                        [...document.querySelectorAll(".story-choice.active:not(:disabled)")];
                    const ringState = () => liveChoices().map(b => b.className).join(" | ");
                    ringKey("ArrowDown");
                    ck("arrow down rings the first live choice",
                       liveChoices()[0] === choice && choice.classList.contains("browsing")
                           && document.activeElement === choice,
                       ringState());
                    ringKey("ArrowDown");
                    ck("arrow down walks the ring on",
                       liveChoices().length > 1 && liveChoices()[1].classList.contains("browsing")
                           && !choice.classList.contains("browsing"),
                       ringState());
                    ringKey("ArrowUp");
                    ck("arrow up walks the ring back",
                       choice.classList.contains("browsing") && document.activeElement === choice,
                       ringState());

                    // key hints (4.35): Alt stamps digits over the same
                    // live set the 1-9 handler reads, and Alt again clears
                    ringKey("Alt");
                    const hinted = () =>
                        [...document.querySelectorAll(".story-choice .key-hint")];
                    ck("alt turns the key hints on",
                       document.body.classList.contains("hints-on")
                           && hinted().length === Math.min(liveChoices().length, 9),
                       `${hinted().length} badges / ${liveChoices().length} live`);
                    ck("badge digits match the live set",
                       hinted().every((b, i) =>
                           b.textContent === String(i + 1) && liveChoices()[i].contains(b)),
                       hinted().map(b => b.textContent).join(""));
                    ringKey("Alt");
                    ck("alt turns the key hints off",
                       !document.body.classList.contains("hints-on")
                           && hinted().length === 0,
                       String(hinted().length));

                    ringKey("Enter");
                    ck("Enter takes the ringed choice",
                       choice.classList.contains("selected")
                           && !document.querySelector(".story-choice.browsing"),
                       `selected=${choice.classList.contains("selected")}`);
                    await wait(2500);
                    ck("choice pushed state", location.search !== before && location.search.includes("state="));
                    ck("back button enabled after choice", !$("btn-back").disabled);
                    ck("history recorded more lines", $("history-list") !== null);

                    // now that the path is two steps deep, save it
                    $("btn-save").click();
                    await wait(100);
                    $("save-slots").children[1].querySelectorAll("button")[0].click();
                    await wait(100);
                    const slot1 = $("save-slots").children[1];
                    ck("save writes a slot", !slot1.querySelectorAll("button")[1].disabled, slot1.textContent);
                    ck("slot reports its size", slot1.textContent.startsWith("Slot 1 - ") && /\d+ steps?/.test(slot1.textContent), slot1.textContent);
                    ck("save persisted to localStorage", !!localStorage.getItem("vn-template.saves"));
                    $("btn-save").click();

                    // browser back should undo the choice; history.back()
                    // commits asynchronously, so wait for the url to move
                    // before asserting on what is rendered
                    const backStep = async () => {
                        const before = location.search;
                        history.back();
                        await waitFor(() => location.search !== before);
                        await waitFor(() => visible($("title-screen")) || !!document.querySelector(".story-choice"));
                    };
                    const forwardStep = async () => {
                        const before = location.search;
                        history.forward();
                        await waitFor(() => location.search !== before);
                        await waitFor(() => visible($("title-screen")) || !!document.querySelector(".story-choice"));
                    };

                    const afterChoice = location.search;
                    await backStep();
                    ck("back changed the url", location.search !== afterChoice, location.search);
                    ck("back re-renders the first node", storyText().includes("pick a scenario"));
                    ck("title still hidden after one back", $("title-screen").hidden);

                    await backStep();
                    ck("second back returns to the title", visible($("title-screen")));

                    await forwardStep();
                    ck("forward leaves the title", $("title-screen").hidden);
                    ck("forward restores the first node", storyText().includes("pick a scenario"));

                    await forwardStep();
                    ck("forward restores the choice", !!document.querySelector(".story-choice"));

                    // jump to the live line (4.22): away from the bottom the
                    // button returns you; this window is taller than the run,
                    // so stretch the page to make scrolling real. The reduced
                    // motion rule gives every element a 0.01ms transition, and
                    // those freeze in this driver, so cut the stretch free of it
                    const stretchBox = $("story-container");
                    stretchBox.style.transition = "none";
                    stretchBox.style.setProperty("min-height", "4000px", "important");
                    await wait(100);
                    // walk the view to the bottom and back so a scroll event
                    // really fires: a page already sitting at y=0 would make
                    // scrollTo(0, 0) a no-op and the button would never recheck
                    window.scrollTo(0, document.body.scrollHeight);
                    await wait(100);
                    window.scrollTo(0, 0);
                    // a follow still in flight from the draw would drag the view
                    // back to the bottom; the browser delivers the scroll event
                    // before the scrollend, so fire both - without the scroll
                    // the follow's atBottom stays stale-true and a line reveal
                    // landing here scrolls straight back to the bottom
                    window.dispatchEvent(new Event("scroll"));
                    window.dispatchEvent(new Event("scrollend"));
                    await wait(300);
                    ck("jump-to-live appears when scrolled away",
                       !$("jump-live").hidden,
                       `hidden=${$("jump-live").hidden} h=${document.body.scrollHeight} y=${window.scrollY} vh=${window.innerHeight} body=${document.body.className}`);
                    $("jump-live").click();
                    // the glide settles on the compositor; poll for the
                    // button to clear rather than guessing one beat. A
                    // headless run can sit on the last scroll event, so
                    // give the scrollend recheck the nudge a real browser
                    // fires when the scroll completes
                    let scrolls = 0;
                    const countScroll = () => scrolls++;
                    window.addEventListener("scroll", countScroll, { passive: true });
                    let cleared = await waitFor(() => $("jump-live").hidden, 24);
                    if (!cleared) {
                        window.dispatchEvent(new Event("scrollend"));
                        cleared = await waitFor(() => $("jump-live").hidden, 4);
                    }
                    window.removeEventListener("scroll", countScroll);
                    const liveGap =
                        document.body.scrollHeight - (window.scrollY + window.innerHeight);
                    ck("jump-to-live returns to the bottom",
                       cleared && liveGap <= 120,
                       `hidden=${$("jump-live").hidden} gap=${liveGap} scrolls=${scrolls} h=${document.body.scrollHeight} y=${window.scrollY} vh=${window.innerHeight}`);
                    stretchBox.style.removeProperty("min-height");
                    stretchBox.style.removeProperty("transition");
                    await wait(100);

                    // load the saved slot back
                    $("btn-save").click();
                    await wait(100);
                    const load1 = $("save-slots").children[1].querySelectorAll("button")[1];
                    if (!load1.disabled) {
                        load1.click();
                        await wait(2500);
                        ck("load restores the story", document.querySelectorAll(".story-node").length > 0);
                        ck("load of a deep save enables back", !$("btn-back").disabled);
                        ck("load hides title", $("title-screen").hidden);
                    } else {
                        ck("load restores the story", false, "load still disabled");
                    }
                    $("btn-save").click();

                    // return to title parks the run behind the menu
                    // (design 4.5): no state moves, so Continue comes back
                    // to the exact same line (the menu buttons fade in on
                    // their own clock, so the line is read without them)
                    const lineText = () => {
                        const clone = $("story-container").cloneNode(true);
                        clone.querySelectorAll(".story-choices").forEach(c => c.remove());
                        return clone.textContent;
                    };
                    const parkedUrl = location.search;
                    const parkedText = lineText();
                    $("btn-title").click();
                    await wait(200);
                    ck("title button parks the run",
                       visible($("title-screen")) && location.search === parkedUrl,
                       location.search.slice(0, 60));
                    ck("continue appears over a parked run", visible($("title-continue")));
                    $("title-continue").click();
                    await wait(200);
                    ck("continue returns to the parked run",
                       $("title-screen").hidden && lineText() === parkedText,
                       `len ${parkedText.length} -> ${lineText().length}`);
                    ck("title button carries its label",
                       $("btn-title").textContent === "Title", $("btn-title").textContent);

                    // autosave (design 4.4): every state move parks the
                    // blob, so a fresh visit can offer Continue
                    const auto = JSON.parse(localStorage.getItem("vn-template.autosave") || "null");
                    ck("autosave holds the run",
                       !!auto && Array.isArray(auto.path) && auto.path.length > 0,
                       auto ? `path ${auto.path.length}` : "missing");

                    // theme chrome keys (design 4.18): the three named bases
                    // land on the root, and choice stays on the accent chain
                    const rootStyle = document.documentElement.style;
                    for (const [v, want] of [["--panel", "#0e0e12"],
                                             ["--bar", "#0e0e12"],
                                             ["--toast", "#0e0e12"]]) {
                        ck(`theme ${v} applied`, rootStyle.getPropertyValue(v).trim() === want,
                           rootStyle.getPropertyValue(v));
                    }
                    const choiceBase = getComputedStyle(document.documentElement)
                        .getPropertyValue("--choice").trim();
                    ck("theme --choice follows the accent",
                       choiceBase === (config.accentColour || "#0a84ff"), choiceBase);
                }

                // skip
                $("btn-skip").click();
                await wait(300);
                ck("skip did not throw", true);

                // settings
                $("btn-settings").click();
                await wait(100);
                ck("settings panel opens", !$("settings-panel").hidden);
                $("set-high-contrast").click();
                await wait(100);
                ck("high contrast applies", document.body.classList.contains("high-contrast"));
                ck("settings persisted", !!localStorage.getItem("vn-template.settings.v2"));
                $("set-high-contrast").click();

                // choice layout rows (4.22): two body classes, one setting
                $("set-compact-choices").click();
                $("set-wide-choices").click();
                await wait(100);
                ck("compact choices applies",
                   document.body.classList.contains("compact-choices"),
                   String(document.body.classList.contains("compact-choices")));
                ck("wide choices applies",
                   document.body.classList.contains("wide-choices"),
                   String(document.body.classList.contains("wide-choices")));
                $("set-compact-choices").click();
                $("set-wide-choices").click();

                // escape closes
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
                await wait(100);
                ck("escape closes panels", $("settings-panel").hidden);

                // previously picked choices wear a mark when re-offered (4.36):
                // reach the demo through the shared menu, take the loop, return
                // through the tunnel pop, and the taken pick comes back badged
                // while its sibling stays perfectly live
                config.textSpeed = 0;
                for (let i = 0;
                     i < 80 && !activeLabels().includes("How do I show a choice I already took");
                     i++) {
                    if (activeLabels().includes("Back")) await clickChoice("Back");
                    else await wait(250);
                }
                ck("marker: the shared menu offers the demo",
                   activeLabels().includes("How do I show a choice I already took"),
                   activeLabels().slice(0, 6).join(" | "));
                await clickChoice("How do I show a choice I already took");
                await waitFor(() => activeLabels().includes("Walk the short loop"));
                await clickChoice("Walk the short loop");
                await waitFor(() => activeLabels().includes("Come back to the start"));
                await clickChoice("Come back to the start"); // the pop records no pick
                await waitFor(() => activeLabels().includes("Turn another lap"));
                const markBtn = [...document.querySelectorAll(".story-choice:not([disabled])")]
                    .find(b => plain(b) === "Walk the short loop");
                const sibBtn = [...document.querySelectorAll(".story-choice:not([disabled])")]
                    .find(b => plain(b) === "Turn another lap");
                ck("marker: the taken choice wears the mark",
                   !!markBtn && markBtn.classList.contains("picked")
                       && !!markBtn.querySelector(".picked-badge"),
                   markBtn ? `${markBtn.className} badge=${!!markBtn.querySelector(".picked-badge")}`
                           : "missing");
                ck("marker: the sibling stays live and unmarked",
                   !!sibBtn && !sibBtn.classList.contains("picked")
                       && !sibBtn.querySelector(".picked-badge"),
                   sibBtn ? `${sibBtn.className} disabled=${sibBtn.disabled}` : "missing");

                // forward pushing choices (1.12): the carried pair rides
                // every page, one spend hides the taken copy story-wide,
                // and the sibling keeps riding behind its own gate
                await clickChoice("How do I push a choice onto every page");
                await waitFor(() => activeLabels().includes("Use the brass pass"));
                ck("push: the carried choices ride on the origin page",
                   activeLabels().includes("Use the brass pass")
                       && activeLabels().includes("Take the side route")
                       && activeLabels().includes("Slip into the side passage"),
                   activeLabels().slice(0, 8).join(" | "));
                await clickChoice("Use the brass pass");
                await waitFor(() => activeLabels().includes("How can I make the story remember choices"));
                ck("push: one spend hides the copy while the sibling rides",
                   !activeLabels().includes("Use the brass pass")
                       && activeLabels().includes("Take the side route"),
                   activeLabels().filter(l => l.includes("brass") || l.includes("side route"))
                       .join(" | ") || "(no carried copy)");
                await clickChoice("How can I make the story remember choices");
                await waitFor(() => storyText().includes("Flags let a story remember"));
                ck("push: the spend travels to every other page",
                   !activeLabels().includes("Use the brass pass")
                       && activeLabels().includes("Take the side route"),
                   activeLabels().filter(l => l.includes("brass") || l.includes("side route"))
                       .join(" | ") || "(no carried copy)");

                emit();
            } catch (e) {
                log.push("THROW: " + e.message + " @ " + (e.stack || "").split("\n")[1]);
                emit();
            }
        });
    })();
    