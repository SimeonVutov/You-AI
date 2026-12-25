// Execute the bundled drawing logic with instrumented SVG/canvas stand-ins.
// This checks runtime errors and controls, not browser layout or pixel quality.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const assets = path.join(__dirname, "../src/youai/localviz");
const root = process.argv[2];
const read = name => JSON.parse(fs.readFileSync(path.join(root, "gallery", name), "utf8"));

class Element {
    constructor(tag) {
        this.tag = tag;
        this.style = {};
        this.children = [];
        this.isConnected = true;
        this.classList = { toggle() {} };
    }
    get firstChild() { return this.children[0] ?? {}; }
    setAttribute(key, value) { this[key] = value; }
    append(...nodes) {
        this.children.push(...nodes);
        for (const n of nodes) if (typeof n === "object") n.parent = this;
    }
    remove() { this.parent.children = this.parent.children.filter(x => x !== this); }
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
    addEventListener(name, fn) { this["on" + name] = fn; }
    getBoundingClientRect() { return { width: 340 }; }
    getContext() {
        return new Proxy({}, {get: (_, k) => (...args) => {
            if (k === "measureText") return {width: String(args[0]).length * 7};
            if (args.some(x => typeof x === "number" && !Number.isFinite(x))) {
                throw Error("non-finite " + String(k));
            }
        }});
    }
    *all() {
        yield this;
        for (const child of this.children) if (child instanceof Element) yield* child.all();
    }
}

const main = new Element("main");
const env = {
    window: {}, getComputedStyle: () => ({ color: "#222" }), devicePixelRatio: 1,
    requestAnimationFrame: f => f(), cancelAnimationFrame() {},
    ResizeObserver: class { observe() {} disconnect() {} },
    document: {
        head: new Element("head"), createElement: t => new Element(t),
        createElementNS: (_, t) => new Element(t), createTextNode: t => t,
        querySelector: () => main
    },
    land: JSON.parse(fs.readFileSync(path.join(assets, "land.json"), "utf8"))
};
env.window = env;
const code = fs.readFileSync(path.join(assets, "renderer.js"), "utf8");
const index = code.lastIndexOf("try {");
assert(index > 0);
vm.runInNewContext(code.slice(0, index) + "window.render = render;})();", env);
const errors = [];
let controls = 0, panels = 0;
function run(spec, id) {
    try {
        env.render(spec);
        const nodes = [...main.all()];
        assert(nodes.some(n => ["svg", "canvas"].includes(n.tag)));
        for (const input of nodes.filter(n => n.tag === "input" && n.oninput)) {
            for (const v of [input.min, input.max]) {
                input.value = v;
                input.oninput();
                controls++;
            }
        }
        panels++;
    } catch (e) {
        errors.push([id,spec.viz,String(e)]);
    }
}
for (const family of read("manifest.json")) {
    for (const row of read(family.file)) {
        for (const spec of row.compiled) run(spec,row.id);
    }
}
run({viz:"map",title:"Locations",points:[["A",52,4],["B",43,23]]},"map");
console.log({panels, controls, failures:errors.length, first:errors.slice(0,4)});
if(errors.length) process.exitCode = 1;
