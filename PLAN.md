# Implementation plan and decisions

**Decision** — keep guest operations visible above CIR until the frontend has shared whatever it can prove. Lower the successful case and the original fallback to ordinary control flow. Use runtime observations as data in AOT programs. Any policy for compiling or selecting a new entry belongs in the guest.

The [authoring guide](CASES.md) covers the interface. The [measurements](RESULTS.md) document what the workloads exercise and the decision about tiering.

## 1. Share a check for known fields

- [x] Pin the standalone backend in [Scheme core](../coil-scheme/core/Coil.toml) and build the JS frontend, Scheme assembler and matching runtimes on macOS.
- [x] Capture a field fixture and the corresponding expression in the js-yaml parser, with source locations, Scheme, assembly and disassembled ARM64 words.
- [x] Check receiver identity, symbolic keys, source sites, descriptor coverage and slot ordinals before emitting unchecked loads.
- [x] Emit one layout decision and one storage choice. On a miss execute both original operations in order.
- [x] Reject unsupported plans and verify a second pair of field names, observable effects, GC safety and the linked code.

**Outcome** — [the first experiment](FIRST-EXPERIMENT.md) verifies both storage arms. YAML uses backing storage for the hot pairs, so testing only a small inline object would have missed the important case.

## 2. Let runtime observations supply layouts in AOT code

- [x] Exercise `o.x + o.y` on input from `JSON.parse`.
- [x] Learn both offsets together without reading property values. Keep traced property sites and immediate offsets in a private vector.
- [x] Share the guard while selecting the current storage owner. A table index and a constant slot have distinct contracts.
- [x] Bound the inspection budget and test changing shapes, accessors, reentry and disabled sites. Instrument outcomes and completed fallback time separately from normal builds.

**Outcome** — `orders` exercises a layout learned at runtime for `quantity` and `cents`. No machine code needs to change. A missing property stays generic because an inherited value may appear later.

## 3. Compose reads, arithmetic and calls

- [x] Check both integer tags and the exact JS sum range. Generic addition receives the saved values on failure.
- [x] Save a method before its arguments. Verify replacement, noncallables, proxies, throws, reentry and moving collections.
- [x] Track live representations at normal and exceptional exits. Invalidate mutable facts after guest calls and reject a derived pointer across collection.
- [x] Inspect the complete [invoice](examples/invoice.js) path in ARM64. Reject missing proofs, wrong operand roles, inconsistent slot kinds and unexpected effects in the primitive definitions.
- [x] Use workload traces to extend the call rule to cached getters and wide calls. Construct the large-argument packet on a miss.
- [x] Map macOS samples to guest source locations. Inline tiny global predicates under a weak identity guard and check the hit and miss paths in the parser's ARM64.

**Outcome** — The getter rule reloads the current descriptor and keeps the original receiver. The wide-call rule covers functions such as the parser's five-argument `composeNode` and nine-argument `storeMappingPair`. Floating-point arithmetic and user-defined conversions keep their full guest semantics.

## 4. Extract the language interface

- [x] Implement the `.cases` reader and typed operation descriptions. Derive control flow, diagnostics and checks from the same terms.
- [x] Separate rule descriptions from runtime sites, layouts and language-specific calling conventions.
- [x] Build a standalone [Scheme comparison](examples/numbers.cases) and inspect its guarded CIR paths and fallback.
- [x] Extract [direct native field lowering](cir/src/fields.coil) into an optional package. Test constant offsets, private table offsets and several tagged index encodings.

**Outcome** — The common package has no dependency on the JS runtime or Stogir. The optional CIR package carries its own backend pin. Neither requires a change to the Coil compiler.

## 5. Decide when JIT compilation earns its cost

- [x] Compare two self-contained CIR entries, one loading a table and one with fixed offsets. Include translation, compilation, mapping, code size, heap, resident memory and an estimate of calls needed for amortization.
- [x] In an isolated [guest policy](tier/src/site.coil), compile from a pointer-free snapshot, check it again before publication, leave active code mapped until its last return, and stop after repeated misses.
- [x] Test the complete routed call separately from the optimistic cost of the two leaf entries. Keep the JS AOT path independently usable.

**Decision** — Keep per-pair JIT compilation out of Coil JS. A whole function or loop that can remove several checks and calls per entry is the next candidate if profiles show enough repeated work. Require a benefit on a held-out application after charging compilation, dispatch and retained memory. A change to CIR or Coil's JIT needs evidence of a specific backend limitation.

## Next experiment proposed by the profiles

Start with the `removeEmpty` loop in Changes. It tests `array[i]` and can read it again as the argument to `ret.push`. [The primitives](../coil-js/engine/js.prims) already have fast indexed loads and guarded pushes. [The loop optimizer](../coil-js/src/js/loops.coil) can reserve space for some numeric appends. The opportunity is to share the input checks while carrying a tagged value, which may be a string or an object.

1. Prove a dense ordinary input, an in-bounds integer index, a fresh destination distinct from the input and the original `push` on a protected prototype chain. Refuse an accessor or proxy. The existing `%js-dense-prefix` check permits holes. A hole may read from a prototype and must exit before an unchecked load can be used as a JS value.
2. Keep the tested element as a live tagged value. Reuse it only if the method lookup was effect free. Preserve the write barrier when storing it. A growth allocation can move both buffers. Reload them through roots before the next iteration.
3. On a failed entry guard run the original loop. On an exit after an append resume at the next iteration. Preserve the current index and partial result. A missed check cannot replay a getter or append.
4. Check holes, inherited elements, mutation of `Array.prototype.push`, reentry and collection during growth. Inspect the generated loop for repeated checks. Use `tokenize` as a second case, and require independent evidence before adding a runtime compiler for the loop.
