# Coil Dynamic

Build a reusable way to specialize dynamic language operations above CIR. Start with JavaScript on Coil's existing AOT path. The first question is whether a language author can describe an ordinary property read once and have the compiler share its checks across an expression.

The [planner](src/plan.coil) runs inside the [Coil JS frontend](../coil-js/src/js/specialize.coil). It accepts offsets certified at function entry or learned at a site in an AOT program. See the [implementation plan](PLAN.md) and [first experiment](FIRST-EXPERIMENT.md).

On Apple Silicon macOS, place this directory beside `coil-js` and `coil-scheme`. Follow the [JS build instructions](../coil-js/bench/js/README.md) and put `coil`, Node, and LLVM's `llvm-mc` on your path.

```sh
coil test
python3 tools/check.py --apps
../coil-js/coil-js --specialize profile examples/observed.js -o build/observed
build/observed
```

The last program prints 1600. Its first read learns both offsets, then 99 attempts hit. Profiling writes counts to standard error. Omit `--apps` to run just the small programs. The checks leave the Scheme expansion, assembly, paired disassembly and build identities under `build/check` for inspection.

## What the language author writes

Consider `s.position === s.lineStart` in a parser. A property cache can answer each lookup separately. A compiler that knows the layout of `s` can check it once, load both fields directly, and then compare the results. A getter for `position` might change `lineStart`, so that shortcut requires evidence that both are ordinary data properties.

Here is the proposed interface in pseudocode. The language author describes one operation and its cases. The optimizer discovers where it can combine them.

```text
operation GetNamed(receiver, key, site)
    fallback JS.getName(receiver, site)

    case OwnData(plan)
        require ordinaryDataSlot(plan, key) as slot
        guard matchesLayoutAndStorage(receiver, plan) as layout
        return loadSlot(receiver, layout, slot)
```

The JS adapter checks that the plan covers this key, descriptor kind and slot. The runtime guard connects that plan to the current receiver and storage. The result is a reusable fact on the successful edge. A fact about layout says where to read. The value in the slot still needs its own type check.

In the first implementation a failed guard runs the original compiled operations, which retain their own caches, source locations and exception behavior. Only the miss path needs to fetch the individual cache records. If the compiler already knows the necessary facts, the same case needs no new guard.

## Ownership

| Component | Responsibilities |
| --- | --- |
| Language adapter | Operation semantics, value representation, legal guards, layout and prototype rules, slow calls, rooting and exception conventions |
| Coil Dynamic | Keep operation identities until specialization, track facts by value and control path, select cases, share guards, preserve evaluation order and construct exits |
| CIR and Stogir | Compile ordinary typed operations, branches, loads, calls and cold blocks to native code |
| Guest runtime or metaprogram | Collect feedback, decide when to compile, publish entry addresses and keep active code alive |

Keep a single generic implementation of each operation. Initially that is the existing [Coil JS runtime](../coil-js/src/runtime/objects.cc). A checked language definition can take over an operation after its behavior is verified. AOT and JIT may supply different evidence to the same case. Neither needs to change how the Coil compiler binds names.

## What we can reuse

- [JSL](../aot-kit-gradual/docs/JSL.md) has executable abstract operations, named exits and explicit links to specification clauses. Keep the idea of [checking effect claims after lowering](../aot-kit-gradual/src/jsl_lower.coil). Its partial definitions document missing semantics, so importing the library wholesale would risk regressions.
- [The earlier tree traversal analysis](../aot-take-2-reusable-2026-09-23/OPTIMIZATION-PLAN.md) explains why a safe load inside a generic getter can leave the caller with too little information. Keep symbolic keys and the successful guard visible to the caller.
- [Coil JS primitives](../coil-js/engine/js.prims) already implement the layout and field operations needed for the first experiment. [The dynamic JIT prototype](../dyn-jit-poc/src/jit.coil) shows how to use CIR branches to recover live values at an exit.
- [SpiderMonkey CacheIR](https://source.firefox.dev/docs/js/cacheir.html) separates reusable operations from site data. [V8 Maglev](https://v8.dev/blog/maglev) tracks facts learned from checks and discards unstable ones after effects. [JavaScriptCore B3](https://webkit.org/blog/5852/introducing-the-b3-jit-compiler/) shows how a backend can make frequent exits cheaper if ordinary branches become expensive.
