// The native app owns conversations. Attach only the selected deployment IDs.
(() => {
    const key = "you-ai.bindings.v1";
    const original = window.fetch.bind(window);
    let selection = { mode: "auto", bindings: {} };
    const catalog = original("/you-ai/catalog").then(response => response.json());

    const ready = catalog.then(({ speakers, models, designers }) => {
        let saved;
        try {
            saved = JSON.parse(localStorage.getItem(key));
        } catch {
            return;
        }

        for (const name of Object.keys(speakers)) {
            const id = saved?.bindings?.[name];
            if (Object.hasOwn(models, id)) selection.bindings[name] = id;
        }
        if (Object.hasOwn(speakers, saved?.mode)) selection.mode = saved.mode;
        if (Object.hasOwn(designers, saved?.designer) || saved?.designer === "@reference") {
            selection.designer = saved.designer;
        }
    });

    window.fetch = async (input, init) => {
        const url = new URL(input instanceof Request ? input.url : input, location.href);
        if (url.origin !== location.origin ||
            !["/v1/chat/completions", "/chat/completions"].includes(url.pathname)) {
            return original(input, init);
        }

        await ready;
        const request = new Request(input instanceof Request ? input : url, init);
        request.headers.set("X-You-AI", JSON.stringify(selection));
        return original(request);
    };

    window.addEventListener("DOMContentLoaded", async () => {
        await ready;
        const { speakers, models, designers, designer } = await catalog;
        const host = document.createElement("you-ai-controls");
        const root = host.attachShadow({ mode: "open" });
        document.documentElement.append(host);
        root.innerHTML = `
            <style>
                :host { color-scheme:light dark; font:14px/1.45 system-ui,sans-serif; }
                button,select { font:inherit; border:1px solid #8795a562; border-radius:12px;
                    color:inherit; background:Canvas; padding:9px 13px; cursor:pointer; }
                button:focus-visible,select:focus-visible { outline:3px solid #399c93; }
                #open { position:fixed; z-index:2147483640; right:14px; top:calc(58px + env(safe-area-inset-top));
                    box-shadow:0 3px 14px #0002; font-weight:600; color:CanvasText; font-size:13px; }
                #open::before { content:""; display:inline-block; width:8px; height:8px;
                    margin-right:7px; border-radius:50%; background:#1baf92; }
                dialog { width:min(360px,calc(100vw - 64px)); box-shadow:0 12px 48px #0003;
                    border:1px solid #8795a558; border-radius:20px; padding:22px; background:Canvas; color:CanvasText; }
                dialog::backdrop { background:#08152073; }
                header,footer { display:flex; align-items:center; justify-content:space-between; }
                h2 { font-size:20px; margin:0; letter-spacing:-.4px; }
                label { display:grid; gap:5px; font-size:13px; font-weight:600; margin-top:14px; }
                select { width:100%; min-width:0; font-size:16px; font-weight:400; }
                output { display:block; font-size:13px; opacity:.8; overflow-wrap:anywhere; margin-top:12px; }
                footer { margin-top:22px; }
                #apply { color:white; background:#08776b; border-color:transparent; font-weight:600; }
                #close { padding:5px 11px; font-size:17px; }
            </style>
            <button type="button" id="open" aria-haspopup="dialog">You-AI</button>
            <dialog aria-labelledby="heading">
                <header><h2 id="heading">You-AI models</h2><button id="close" aria-label="Close">×</button></header>
                <output aria-live="polite"></output>
                <section></section>
                <footer><button id="reset">Reset</button><button id="apply">Apply</button></footer>
            </dialog>`;

        const get = selector => root.querySelector(selector);
        const title = name => name[0].toUpperCase() + name.slice(1);
        const dialog = get("dialog");
        const fields = new Map();

        function dropdown(label, entries) {
            const row = document.createElement("label");
            row.textContent = label;
            const field = document.createElement("select");
            field.setAttribute("aria-label", label);
            for (const [value, text] of entries) field.add(new Option(text, value));
            row.append(field);
            get("section").append(row);
            return field;
        }

        const mode = dropdown("Answer mode", [
            ["auto", "Auto · choose per message"],
            ...Object.keys(speakers).map(name => [name, title(name)])
        ]);
        for (const [name, role] of Object.entries(speakers)) {
            const options = Object.entries(models);
            if (!Object.hasOwn(models, role)) options.unshift(["", "Unavailable · choose a model"]);
            fields.set(name, dropdown(title(name), options));
        }

        const visual = designer && dropdown("Visual designer", [
            ["", "Default · " + (designers[designer] ?? "reference layout")],
            ["@reference", "Reference layout · no designer call"],
            ...Object.entries(designers)
        ]);

        function fill(current) {
            if (visual) visual.value = current.designer ?? "";
            mode.value = current.mode;
            for (const [name, field] of fields) {
                field.value = current.bindings[name] ?? (Object.hasOwn(models, speakers[name]) ? speakers[name] : "");
            }
        }

        function status() {
            get("#open").textContent = "You-AI · " + title(selection.mode);
        }
        status();
        get("#open").onclick = async () => {
            fill(selection);
            dialog.showModal();
            const info = await original("/you-ai/status").then(r => r.json());
            get("output").textContent = info.status;
        };
        get("#close").onclick = () => dialog.close();
        get("#reset").onclick = () => fill({ mode:"auto", bindings:{} });
        get("#apply").onclick = () => {
            const bindings = {};
            for (const [name, field] of fields) {
                if (field.value) bindings[name] = field.value;
                if (!field.value && mode.value === name) {
                    field.focus();
                    return;
                }
            }
            selection = {mode:mode.value, bindings, designer:visual?.value ?? ""};
            try {
                localStorage.setItem(key, JSON.stringify(selection));
            } catch {
                // Private browsing may restrict storage. Keep this tab usable.
            }
            status();
            dialog.close();
        };
    });
})();

// Observe only artifact links. Native Markdown and history remain in charge.
(() => {
    const selector = 'a[href*="/you-ai/artifacts/"]';
    const frames = new WeakMap();

    function embed(link) {
        const url = new URL(link.href, location.href);
        const previous = frames.get(link);
        if (previous?.isConnected && previous.src === url.href) return;
        previous?.remove();

        if (url.origin !== location.origin ||
            !/^\/you-ai\/artifacts\/[0-9a-f]{32}$/.test(url.pathname) ||
            url.search || url.hash) return;

        const frame = document.createElement("iframe");
        frame.title = "Interactive visual";
        frame.loading = "lazy";
        frame.sandbox = "allow-scripts";
        frame.style.cssText = "display:block;width:100%;height:min(68vh,620px);border:0";
        frame.src = url.pathname;
        link.after(frame);
        frames.set(link, frame);
    }

    function scan(node) {
        if (node.nodeType !== 1) return;
        if (node.matches(selector)) embed(node);
        node.querySelectorAll(selector).forEach(embed);
    }

    document.addEventListener("DOMContentLoaded", () => {
        scan(document.body);
        new MutationObserver(changes => {
            for (const change of changes) {
                if (change.type === "attributes" && change.target.tagName === "A") {
                    embed(change.target);
                }
                change.addedNodes.forEach(scan);
            }
        }).observe(document.body, { childList: true, subtree: true, attributeFilter: ["href"] });
    });
})();
