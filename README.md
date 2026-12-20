# Coil Dynamic

Coil Dynamic specializes operations while the frontend can still tell which receiver, key, call target and source location each operand belongs to. The JavaScript client uses it in optimized AOT builds. The [Scheme example](examples/scheme.coil) uses the same rule reader. A separate [CIR adapter](cir/src/fields.coil) lets a native compiler consume a checked field plan directly.

## Try it

Use Apple Silicon macOS for the linked checks. Keep `coil-dynamic`, `coil-js`, `coil-scheme` and `hl` beside one another. Install Coil and the [Coil JS prerequisites](../coil-js/bench/js/README.md), with Node, Python 3 and LLVM’s `llvm-mc` on `PATH`. The first application check fetches and bundles its pinned inputs if they are missing.

```sh
coil test
python3 -B tools/check.py --apps
../coil-js/coil-js --specialize profile examples/invoice.js -o build/invoice
build/invoice
```

[The invoice program](examples/invoice.js) prints `15 15` and then `852`. The last input changes the credit from a number to a string. The layout still matches. The addition guard fails, so generic JS addition concatenates `8` and `"5"`. The method appends its fee of `2`.

Profile mode writes rule definitions and paired source sites to standard error at compile time, then counters at run time. Use `--specialize on` for normal optimized builds and `--specialize off` to exercise the generic implementation. The checker runs all three modes. Omit `--apps` to skip npm workloads or use `--all-apps` to check all ten bundles.

## Why JavaScript needs this

Consider `o.record(o.debit + o.credit)`. The program must save the method **before** reading the operands. Reading `debit` can invoke a getter that changes `credit`. Converting either operand to a primitive can run more guest code. If the operation throws after one of those effects, retrying the expression can run that effect twice.

The JS frontend can still issue a short path for ordinary data. It checks a layout once for the pair, loads both fields from their current storage, and checks the values before using integer addition. The same call rule guards the saved function and invokes its compiled closure directly. Every miss resumes at the first operation that has yet to run. Scheme handles rooting and exception transfer.

The same principle applies to a global like `is_WHITE_SPACE(ch)` in a parser. The declaration can be simple enough to inline while the name is still replaceable. After the ordinary lookup and argument evaluation, the compiler can test the saved function against a weak reference to the declaration. On a match, testing one bit can answer the question. On a miss, the saved function gets the saved argument.

This explains a difference from a Scheme numeric operation that already knows its operand types or a Clojure record read with a known representation. Once a frontend lowers each JS step to an opaque runtime call, even an excellent native backend has little evidence for sharing work across those calls. The useful information is a fact about **this receiver on this control-flow path**. It can be narrower and cheaper than inferring types for a whole program.

## Where to look

| Concern | Implementation |
| --- | --- |
| Field coverage, effect invalidation, live values and exits | [Planner](src/plan.coil) and [flow checks](src/flow.coil) |
| Operation definitions and validation | [Reader](src/reader.coil), [cases](src/cases.coil) and [JS definitions](../coil-js/src/js/operations.cases) |
| Assignment of source identities, runtime evidence and the call ABI | [JS adapter](../coil-js/src/js/specialize.coil) and [primitive contracts](../coil-js/engine/contracts.coil) |
| Lowering to ordinary control flow | [Scheme](src/scheme.coil) and [native CIR](cir/src/fields.coil) |
| Shape learning and accessor lookup | [JS object runtime](../coil-js/src/runtime/objects.cc) |
| Inlining through mutable function bindings | [Predicate recognition](../coil-js/src/js/numtests.coil) and [declaration capture](../coil-js/src/js/stmt.coil) |
| Compilation cost and safe entry lifetime | [Standalone guest](tier/src/main.coil) and [site policy](tier/src/site.coil) |

Read [how to add a case](CASES.md), [the first field experiment](FIRST-EXPERIMENT.md), [the implementation plan](PLAN.md) and [measurements](RESULTS.md). Run `python3 -B tools/measure.py` to reproduce the application and compilation-cost measurements. Use `python3 -B tools/profile_sites.py` for macOS sampling by guest source location. The JS path uses no runtime compiler. The separate CIR experiment tests the cost and lifetime of a single version.

## Design sources

- [JSL](../aot-kit-gradual/docs/JSL.md) made abstract operations, effects and exits explicit. The [JSL lowerer](../aot-kit-gradual/src/jsl_lower.coil) motivates checking effects after lowering. Coil Dynamic keeps the existing language runtime as its complete fallback.
- [The earlier traversal experiment](../aot-take-2-reusable-2026-09-23/OPTIMIZATION-PLAN.md) illustrates why specializing inside a generic accessor can leave its caller without a reusable fact. [The dynamic JIT prototype](../dyn-jit-poc/src/jit.coil) demonstrates explicit exits in CIR.
- [SpiderMonkey CacheIR](https://source.firefox.dev/docs/js/cacheir.html) separates operation definitions from site data. [V8 Maglev](https://v8.dev/blog/maglev) tracks guard facts and their lifetimes. [JavaScriptCore B3](https://webkit.org/blog/5852/introducing-the-b3-jit-compiler/) describes options for more specialized exits if ordinary cold branches become expensive.
