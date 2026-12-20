# One layout check for two reads

The target is the comparison `state.position === state.lineStart` inside `readPlainScalar` in [the js-yaml workload](../coil-js/bench/js/apps/libraries/yaml.js). Can one rule for reading an ordinary data property optimize both accesses together?

## A small input

The extra reads deliberately exercise the current [layout predictor](../coil-js/src/js/fields.coil). It looks for at least six uses across three distinct field names. Only the first comparison is under test.

```js
function atLineStart(s) {
  const same = s.position === s.lineStart
  return [same, s.position, s.lineStart, s.line, s.line]
}
const record = {position: 7, lineStart: 7, line: 2}
console.log(JSON.stringify(atLineStart(record)))
```

Expected output is `[true,7,7,2,2]`. With the existing split Coil JS tools, the frontend emits one `%js-enter-layout` and six `%js-field-read` operations for this input. If the frontend changes, check that the first two reads still carry the same receiver and plan before interpreting the assembly.

For a local inspection from the `coil-js` directory, save the example as `fields.js` in a scratch directory and pass its path as `$fixture`. These commands use existing binaries.

```sh
node "$fixture"
build/coil-js --script --source-name fields.js "$fixture"
build/coil-js --script --source-name fields.js "$fixture" | build/scheme-asm /dev/stdin --serial
```

The last command emits assembly with encoded ARM64 words. Use the source intervals in `__sc_frames` to locate each read and disassemble the corresponding words. A successful assembly probe establishes code shape only. Run a linked candidate separately for correctness and performance.

## How to implement the first pass

1. In the JS adapter, capture the two ordered reads before the general primitive emitter evaluates the cache operands. Start with [JS primitive lowering](../coil-js/engine/intrinsics.coil) and [Scheme primitive evaluation](../coil-scheme/src/compiler/compile.coil). Keep source locations on both reads. Avoid matching printed Scheme or machine code.
2. Pass the receiver identity, property key, plan identity, ordinal and effect information to the shared library. Check that both ordinals match the same validated plan for that receiver. Reject unknown descriptors, intervening effects and reassigned receivers.
3. Emit [the existing layout primitives](../coil-js/engine/js.prims) through the adapter. The plan established by [enterLayout](../coil-js/src/runtime/objects.cc) distinguishes inline and backing storage. Initially accept only the inline case. Verify that the guard dominates both unchecked loads and no intervening instruction can invalidate it.
4. On failure, evaluate both original reads in source order. Keep site metadata lookups there. Join the two paths with the values already read, then use the existing JavaScript strict comparison. Its operands can have different types even when the layout matches.

```text
if inlineLayoutMatches(s, plan)
    left  = inlineField(s, positionSlot)
    right = inlineField(s, lineStartSlot)
else
    left  = originalRead(s, positionSite)
    right = originalRead(s, lineStartSite)
same = jsStrictEqual(left, right)
```

The layout test may include both a token-validity test and a shape comparison. Count the shared decision for the pair separately from the work done once at function entry.

## Acceptance checks

Run the same source under Node, the generic JS implementation and the specialized path. Compare returned values, thrown values and the complete order of side effects. Include a forced miss with ordinary inputs.

| Case | Required observation |
| --- | --- |
| Ordinary inline fields | One shared layout decision and two fixed-offset loads for the pair. No per-site cache loads on this hit. |
| Same layout, different value type | After `record.position = "7"`, the first result is false. |
| Reordered keys or backing storage | Cold path still reads the correct fields. Confirm the actual storage mode in the runtime. |
| Inherited getter | The getter sees the original receiver. Its changes are visible to the next read. |
| Proxy | The six named traps occur in order, including the two reads of `line`. |
| First read throws | The second read and all remaining reads are skipped. |
| Collection during fallback | The receiver and an object-valued first result survive allocation in the second getter. Run with [`SCHEME_GC_STRESS=1`](../coil-scheme/src/rt/heap.coil) and check object identity. |

Append this case to the small input to catch reordering, repeated reads or stale values.

```js
const events = []
let n = 0
const observed = {
  get position() { events.push("p"); return ++n },
  get lineStart() { events.push("s"); return n },
  line: 2
}
console.log(JSON.stringify(atLineStart(observed)))
console.log(events.join(""))
```

The additional output must be `[true,2,2,2,2]` followed by `psps`.

## Decision after the experiment

Use the [application harness](../coil-js/bench/js/apps/run.py) on this Mac. Start with `yaml`, reserve `orders` as an independent workload, and use `changes` to find missing-property cases. Record toolchain identities and inputs. Verify all checksums before interpreting times.

Collect counts of matched pairs, successful guards, misses by reason and slow calls separately from timing runs. Track compile time, native text size, startup, warm time and run-to-run spread. Inspect allocation, collection and runtime helper costs if the change in code shape has little effect on execution time.

Proceed to [runtime-supplied layouts](PLAN.md#2-let-runtime-observations-supply-layouts-in-aot-code) if the rule is correct and profiles show hot ordinary accesses that lack static layout evidence. If the paired case rarely executes, use the profile to choose the next operation.
