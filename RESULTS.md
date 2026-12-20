# Coil JS and Node on three library workloads

**Compile the JavaScript operations ahead of time and let their data adapt at runtime.** A private table can specialize a property pair even when the compiler has never seen that shape. The direct CIR experiment found too little work to remove from one pair to justify compiling and dispatching a new function for it.

The native programs finished launch plus a 256-record audit in 14–16 ms at the median. Node took 52–54 ms. After warmup Node had the shorter median batch time on all three workloads. The size of the gap depended heavily on the work being done.

## Where time goes

Each engine ran the same bundled JavaScript. [YAML](../coil-js/bench/js/apps/libraries/yaml.js) parses service configuration with js-yaml. [Orders](../coil-js/bench/js/apps/orders.js) parses JSON, validates with Zod and transforms valid orders. [Changes](../coil-js/bench/js/apps/libraries/changes.js) computes line differences between configuration files.

| Batch of 8,192 | Coil JS, ms [Q1–Q3] | Node, ms [Q1–Q3] | Paired time ratio [Q1–Q3] |
| --- | ---: | ---: | ---: |
| YAML | 54.12 [53.75–59.87] | 27.71 [27.44–30.52] | 1.96 [1.95–1.97] |
| Orders | 60.10 [59.83–61.25] | 45.61 [44.56–51.75] | 1.31 [1.27–1.35] |
| Changes | 54.23 [53.83–59.01] | 50.41 [50.03–52.51] | 1.08 [1.06–1.09] |

The first two columns of timings show the median across fresh processes and the middle half of those observations. The last column is the median of the 18 **paired** time ratios, Coil JS divided by Node in each round. Values over one mean the native program took longer.

| Workload | Coil JS launch + audit, ms | Node launch + audit, ms | Coil JS CPU, ms | Node CPU, ms |
| --- | ---: | ---: | ---: | ---: |
| YAML | 14.06 | 52.81 | 446.57 | 342.06 |
| Orders | 16.04 | 54.27 | 503.25 | 645.59 |
| Changes | 14.33 | 51.60 | 446.78 | 499.79 |

Launch plus audit is elapsed time from starting a fresh process through module initialization, 256 complete result records, eight empty batches, output and process exit. CPU time is user plus system time for a separate process running the audit and all eight full batches. It includes work on background threads. The table reports medians and excludes AOT compilation.

| Workload | Compile + link, ms | Native `__text`, bytes | Executable, bytes | Collections |
| --- | ---: | ---: | ---: | ---: |
| YAML | 3288.99 | 9,711,032 | 11,285,816 | 19 |
| Orders | 4121.65 | 11,293,624 | 13,021,832 | 84 |
| Changes | 914.77 | 7,601,848 | 9,039,176 | 56 |

Compile and link time is one invocation of the JS driver with the frontend, assembler and runtime already built. The executable contains its runtime. Collections come from a separate process that reads Scheme's `%gc-count` after the queue drains. A collection count alone does not tell us pause time or allocation volume.

## What the guards saw

A separate instrumented executable ran each workload with the same inputs and counts. Each pair below is **hits / misses** at sites selected by the frontend. A dash means the rule did not run. The counters include initialization, audit and warmup.

| Workload | Fixed pair | Learned pair | Checked sum | Completed field misses | Time in completed misses, ns |
| --- | ---: | ---: | ---: | ---: | ---: |
| YAML | 6,024,594 / 131,584 | — | — | 131,584 | 4,276,812 |
| Orders | — | 117,191 / 1 | — | 1 | 167 |
| Changes | — | — | — | 0 | 0 |

| Workload | Ordinary calls | Wide calls | Getters | Inlined predicates |
| --- | ---: | ---: | ---: | ---: |
| YAML | 4,934,403 / 296 | 1,710,592 / 0 | — | 18,431,012 / 0 |
| Orders | 3,585,946 / 271,852 | — | 402,203 / 19 | — |
| Changes | 2,759,923 / 527,384 | 1,118,464 / 0 | 128,242 / 1 | — |

- **YAML** used backing storage on every one of its 6,024,594 fixed hits. The 131,584 misses saw stale entry layouts. The predicate guard ran over 18 million times. A correct hit still pays for the ordinary global lookup and identity test.
- **Orders** filled the private table once and reused the offsets of `quantity` and `cents` for 117,191 hits. The transform multiplies them, so it never enters the checked pair addition rule.
- **Changes** exercised calls, including getters and wide calls. It had no qualifying pair of field reads. More work on fixed field offsets alone would miss this workload.

The timer covers both reads on a completed field miss, including instrumentation overhead. It excludes exceptional exits. None of these bundles ran the checked sum rule. [Invoice](examples/invoice.js) exercises it with two exact sums and a string concatenation through the generic operation. Counts establish coverage. They do not measure how much time an operation saved.

## Guest source samples

[The sampler](tools/profile_sites.py) launches each uninstrumented executable with 120,000 items per batch and verifies the results against Node. The first completed batch triggers a three-second macOS `sample` capture at a requested interval of 1 ms. Only the Scheme worker is counted. The script subtracts child visits to find leaf samples and maps PCs inside exact `__sc_lines` intervals to bundle positions. It groups identical function names, including methods on different classes.

| Workload | Worker samples | Mapped | Unmapped | Most common mapped function names |
| --- | ---: | ---: | ---: | ---: |
| YAML | 2,563 | 1,546 | 1,017 | `composeNode` (391), `readPlainScalar` (302), `skipSeparationSpace` (150) |
| Orders | 2,481 | 836 | 1,645 | `_parse` (507), `_processInputParams` (68), `mergeObjectSync` (64) |
| Changes | 2,472 | 667 | 1,805 | `tokenize` (176), `removeEmpty` (131), `extractCommon` (92) |

A PC in native runtime code or a gap in the location table stays unmapped. Especially in Orders and Changes, these samples explain only a fraction of execution. They identify candidates for investigation. They cannot establish which operations account for the difference from Node.

- In YAML the two lines loading `state.implicitTypes[typeIndex]` and invoking `type2.resolve(state.result)` account for 51 and 88 leaf samples respectively. The call can run arbitrary JS. A guard on the state cannot simply move outside this loop.
- In Orders, the push of a validation pair and the construction of `ParseInputLazyPath` account for 54 and 53 samples at the corresponding source columns. Look at the lifetime of that object and its path array before optimizing another field read.
- In Changes the two sites that push into new arrays in `removeEmpty` and `tokenize` account for 56 and 54 samples. These are a useful pair of locations for testing whether one loop check can serve multiple operations.

## Should one property pair trigger a JIT?

The [standalone guest](tier/src/main.coil) uses the [CIR adapter](cir/src/fields.coil) and the same native backend as Scheme. Each entry checks a record shape, reads two tagged integers, checks the sum range and returns the tagged result or a miss sentinel. It has no JS heap or JS fallback inside the entry.

| Operation | Median | What it includes |
| --- | ---: | --- |
| Table entry | 1.2335 ns | 22 CIR instructions and 80 bytes of code |
| Fixed entry | 1.228 ns | 15 CIR instructions and 64 bytes of code |
| Fixed entry through the guest | 4.223 ns | Entry selection, active count and miss accounting |
| First compilation | 269 µs | CIR translation, compilation, mapping and compiler cleanup |
| Warm compilation | 58 µs | Same work after initialization |

Each of the 11 fresh processes performed 31 additional compilations and 21 groups of two million calls per path, rotating the order. Both direct entries pay an indirect call. The actual AOT code can inline the operation.

The median paired saving from embedding the offsets was 0.006 ns per call. The middle half of the 11 process medians ranged from 0.00475 to 0.00650 ns. Individual paired measurements ranged from −0.771 to +0.6195 ns, so the signal is small relative to the noise.

Even taking that saving at face value and ignoring dispatch, dividing compilation time by it gives an optimistic break-even estimate of 9,666,667 calls after warmup or 44,833,334 cold. Routing through the guest cost 2.989 ns **more** per call than the table entry in the median paired sample. Once dispatch is included, there is no break-even point here.

The compiler and driver together have 2,323,784 bytes of native code. One mapping occupies 16,384 bytes. Median peak resident memory for the whole probe was 4,194,304 bytes. The median change in live malloc bytes was 0 after the first compile and 0 after the 31 compile/release cycles. Those deltas exclude the executable mapping and do not measure transient compiler allocations.

Orders has far fewer learned hits than the optimistic threshold. YAML's fixed pairs already use constant offsets. [The next experiment](PLAN.md#next-experiment-proposed-by-the-profiles) would share checks over a loop, with a separate decision about compiling at runtime only if the region can repay dispatch, compilation and memory.

## Measurement conditions

Apple M2 Max with 12 cores, macOS 27.2.1, Node v26.5.0 and Coil 0.2.1 (`80be84f12232`). The measured sources were Coil Dynamic `0a887d6`, Coil JS `c830b21` and Coil Scheme `435a2d5`, with Stogir `ee17aaf7`.

[The harness](tools/measure.py) built all three native programs before timing. Each round rotated the workload order and alternated the first engine. Each full process checked 256 records and ran eight batches of 8,192 items. The first three batches were warmup. The per-process time is the median of the last five. The checksum had to agree in all eight batches. Profiles, GC counters and native sampling ran separately.

The machine was shared. Its one-minute load average was 12.42 at the start and 15.46 at the end. All 18 rounds are included. Use the distributions to judge noise, especially when the two engines' ranges overlap. These are observations about the included workloads on this machine.

## Correctness

[The checker](tools/check.py) passed the six planner tests, malformed rule and primitive checks, standalone Scheme numeric tests, native guard and lifetime tests, and ARM64 code checks. It compared eight JS fixtures with Node in `off`, `on` and `profile` modes, each with normal collection and `SCHEME_GC_STRESS=1`. It also checked a script with a prelude through the module graph.

All ten application bundles matched Node in all three modes. Each execution produced 256 full result records and eight checksums at a batch size of 256. The three timed workloads guided development. The other seven were held out for correctness checks and have no timing claims.

Coil JS passed 347 of 347 regression cases in each of the optimized, compact and unoptimized builds, plus 14 of 14 standalone specification checks. The binaries also ran with forced collection. The selected Test262 directories passed 509 of 509 variants at `d86b2294` under the harness's warning policy. The strict and sloppy variants of `member-expression-async-identifier.js` intentionally read a property on a rejected Promise. Node and the native runner both reported an unhandled rejection and completed the assertions.

## Reproduction

From [Coil Dynamic](README.md), with its sibling checkouts and prerequisites installed, run the following commands separately.

```sh
python3 -B tools/check.py --all-apps
python3 -B tools/profile_sites.py
python3 -B tools/measure.py --rounds 18 --processes 11
```

The local reports are `build/profiles/profiles.json` and `build/measure/results.json`. The archived [timing and counter data](measurements/results.json) and [sampled locations](measurements/profiles.json) retain the process measurements, distributions, toolchain identities and bundle hashes.

Run the broader suites from `../coil-js`.

```sh
python3 -B tests/coil-js.py --jobs 3 --stress
python3 -B tests/coil-js.py --jobs 3 --stress --compact
python3 -B tests/coil-js.py --jobs 3 --stress --no-opt
python3 -B tests/coil-js.py --jobs 3 --stress --standard
python3 -B tests/test262.py --jobs 3 --stress \
  language/expressions/addition language/expressions/call \
  language/expressions/property-accessors language/expressions/strict-equals \
  language/expressions/optional-chaining built-ins/Proxy/get built-ins/Proxy/apply
```
