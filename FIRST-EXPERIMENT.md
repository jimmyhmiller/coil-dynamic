# One layout check for two reads

The first target is `state.position === state.lineStart` in `readPlainScalar` in [js-yaml](../coil-js/bench/js/apps/libraries/yaml.js). A property cache can answer each read independently. A shared check can also establish that there is no getter between them. That permits two adjacent loads from the same storage.

## Reproduce it

```sh
python3 -B tools/check.py --apps
cat build/check/fields.arm64
cat build/check/yaml.arm64
cat build/check/predicate.arm64
cat build/check/invoice.arm64
cat build/check/observed.profile
```

[The small input](examples/fields.js) deliberately reads three distinct names six times to engage the [JS predictor](../coil-js/src/js/fields.coil). The program prints `[true,7,7,2,2]`. Only the first comparison is under inspection.

```js
function atLineStart(s) {
  const same = s.position === s.lineStart
  return [same, s.position, s.lineStart, s.line, s.line]
}
```

[The other input](examples/observed.js) obtains objects from `JSON.parse` and reads `o.x + o.y` one hundred times. It prints `1600`. It needs no extra reads to trigger a prediction. One observation learns the layout. The remaining 99 reads of the pair use the table.

## What the compiler emits

1. The frontend matches adjacent named reads of the same stable local before evaluating the two property sites. It sends the receiver, keys and source positions to [the planner](src/plan.coil).
2. For a predicted layout, `enterLayout` validates the actual descriptors and ordinals once on function entry. Its result is a lexical token, safe from reentrant updates to the original cache. For a learned layout, `learnFields` builds a private table on a miss. [Both helpers](../coil-js/src/runtime/objects.cc) inspect descriptors without reading user values.
3. One comparison checks the current shape for both reads. The hit chooses inline storage or a backing vector once, then loads both values. In the fixed case the offsets are constants. In the observed case they come from the validated table.
4. A failed combination executes both original operations in source order. A getter may change the value seen by the next operation. A throw skips the next read. The continuation receives only the saved results, with no proof of layout after the join.

[The ARM64 verifier](tools/arm.py) maps each operand's source position to its machine-code range and decodes the actual instruction words with `llvm-mc`. For the small input the backing-vector offsets are 3 and 11 bytes from the tagged owner. The inline offsets are 67 and 75. For YAML those pairs are 83 and 99, and 147 and 163. The verifier follows the storage branch, checks both pairs in the same procedure, and requires the invalid-token and stale-shape branches to share a miss. Between the token check and the loads only the shape and current storage are read. The separate invoice check follows both learned storage paths through the integer range check and closure guard to an indirect call.

The `.arm64` files contain the relevant paths. Full Scheme and assembly are beside them. The checker also links real executables, runs each small program with normal collection and with `SCHEME_GC_STRESS=1`, and verifies all output against Node in all three specialization modes.

The same parser loop calls `is_WHITE_SPACE(ch)`. The predicate check follows the actual global load, the weak declaration key and the equality test. It verifies that the failed identity test reaches the call, and that a small integer in range reaches a bit mask without a call. [The mutation fixture](tests/guards.js) replaces and restores a function at one site, including a replacement during evaluation of its argument.

## Acceptance checks

| Case | Observation | Coverage |
| --- | --- | --- |
| Inline fields and backing vectors | One layout decision and one storage choice. Neither field needs a separate site lookup on a fixed hit. | [Fields](examples/fields.js), [behavior](tests/behavior.js) and YAML |
| Same shape, different types | Strict comparison observes `7` versus `"7"`. Addition can concatenate strings, preserve signed zero or throw on mixed BigInt and number. | [Behavior](tests/behavior.js), [observations](tests/observations.js) |
| Mutation, deletion, reordered keys, reentry | Misses are ordered and bounded. No partially updated offset escapes. | [Observations](tests/observations.js) |
| Mapped arguments, captured or different receivers, short-circuit forms | The pair is declined. A skipped expression stays skipped. | [Guards](tests/guards.js) |
| Getter, proxy or throwing read | Complete event traces match Node. An earlier object result survives allocation during a later getter. | [Behavior](tests/behavior.js), [getters](tests/getters.js) |
| Callee replaced during argument evaluation | The saved function receives the original receiver. A numeric miss reuses saved values. A wide call only packs arguments on a miss. | [Calls](tests/calls.js), [invoice](examples/invoice.js) |
| Invalid prediction or effect claim | The planner, reader or primitive checker refuses the case. | [Planner tests](tests/plan_test.coil), [refusal checks](tools/refusals.py) |

## What the workloads changed

YAML's hot pairs use a backing vector, including `position` and `lineStart`. The `orders` workload learns its pair from runtime data. The `changes` workload has no matching pair. Runtime traces identified repeated getters and calls beyond the host register interface, which motivated two additional uses of the same guarded call rule. See [the measurement notes](RESULTS.md) for how those paths are counted and why the JS implementation stays AOT.
