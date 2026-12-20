# Adding an operation

Start with a complete implementation of the operation and one fast case whose success can be checked locally. Keep the operation visible until after the frontend has assigned source sites and receiver identities. A rule describes what can be generated. The adapter decides where it is legal.

## A complete numeric client

The [example](examples/numbers.cases) uses a Scheme fixnum comparison when both operands are fixnums.

```scheme
(checked before
  (guard fixnum? left)
  (also fixnum? right)
  (result %fx-lt/u left right)
  (miss < left right))
```

Here is the complete reader configuration for a client package with a file `src/numbers.cases`. Adjust the dependency path to the checkout.

```toml
[dependencies]
dynamic = { path = "../coil-dynamic" }

[readers]
".cases" = "dynamic.reader/reader"

[modules]
"client.numbers" = "src/numbers.cases"
```

[The reader](src/reader.coil) emits a function named `before` that returns a typed `Rule`, plus a `describe` function for the module. [The client](examples/scheme.coil) passes that rule, a source position, and two saved operands to `dynamic.scheme/checked`. In this example `x` and `y` are already bound Scheme parameters. The code generator never substitutes an unevaluated expression for an operand.

```sh
coil run examples/scheme.coil
python3 -B tools/check.py
```

The first command prints Scheme. The second compiles and runs it using the standalone Scheme compiler and writes the relevant CIR procedure to `build/check/numbers.cir`. Both tag tests mask bit zero. The success block compares the tagged integers directly. Either failed test reaches the same generic numeric comparison. For `(before 4 4.5)` the second test fails and the result is `#t`. A comparison of two big integers also goes through `<`.

Deleting `(also fixnum? right)` leaves an unchecked right operand. The reader rejects the rule before generating a program. Operand coverage alone cannot prove what a primitive means. A client is responsible for verifying its primitive implementations. The Scheme example trusts the standalone compiler's built-in numeric operations. The JS adapter additionally checks its primitive declarations as described below.

## Reading a group of fields

Here are the two cases in [Coil JS](../coil-js/src/js/operations.cases). Their names refer to how the offsets are supplied.

```scheme
(project fixed
  (guard %js-field-layout? receiver token)
  (owner %js-backing/u receiver)
  (choose eq? owner empty)
  (direct %js-inline-field/u receiver index)
  (load %vector-ref/u owner index)
  (miss %js-field-read code receiver site index token 0 0))

(project observed
  (learn %js-pair-layout? observe receiver token 0 0 0 0)
  (owner %js-backing/u receiver)
  (choose eq? owner empty)
  (direct %js-plan-inline/u receiver token index)
  (load %js-plan-field/u owner token index)
  (miss %js-get-name code receiver site 0 0 0 0))
```

1. Collect consecutive named reads of one stable receiver. Stop before a call, mutation, short circuit, or any expression that might change which object the next read addresses. In JS a sloppy function's mapped `arguments` can change a parameter.
2. Give `dynamic.plan/batch` only the key and ordinal pairs the entry check actually validates. When those ordinals are unknown, `observed` assigns entries in a private table. Every read retains its own source site, including duplicate keys. A successful batch owns an ordered projection list. Release it after lowering or allocate it in the compilation arena.
3. Choose a rule that accepts that kind of evidence. The `Source` implementation attaches original locations and can instrument an entire edge. The JS adapter supplies names for the saved receiver, token, storage owner, output slots and site expressions. Use fresh lexical names. See [the JS emitter](../coil-js/src/js/specialize.coil).
4. On success, the common guard dominates the storage choice and every unchecked load. Values come from the current inline storage or the current backing vector. On failure, evaluate the original reads in source order, with the first result live across the second. A consumer of those values cannot repeat the reads on its own miss.

The [learning helper](../coil-js/src/runtime/objects.cc) examines descriptors without invoking JS, then commits both offsets together. There is one table per expression. At most four inspections are allowed. The next incompatible input disables learning. An inherited property, an accessor or an exotic receiver stays on the normal lookup path. The table holds two traced site references and immediate metadata. It never holds a pointer into a movable object.

## Calling the saved target

```scheme
(invoke packed
  (guard %js-worker? callee arity)
  (target %js-worker/u callee)
  (pack vector callee receiver arguments)
  (miss %js-call code packet 0 0 0 0 0))
```

An ordinary `invoke` captures the callee and arguments with `let*`, in source order, while keeping the receiver. The target primitive extracts a closure only after a successful ABI and arity check. Invoking that closure is a guest call and can throw or collect. The generic call receives the same values. An optional `pack` constructs a packet solely on the failure edge.

The JS host interface takes six operands. The method rule handles a receiver, callee and up to four arguments. The packed rule covers ordinary non-spread calls with 5 through 29 arguments. Calls with 32 or more total operands keep the compiler's existing large-vector lowering. Statically resolved calls, built-ins and tail calls can also have their own lowering.

An `invoke` with `resolve` instead handles a zero-argument lookup such as a getter. The resolver can inspect a descriptor and read the current function. It cannot call it. A miss resumes the original lookup. In JS, ordinary data cache hits finish first. The getter probe checks the receiver and up to two ordinary prototypes. Replacing the getter without changing a shape is safe because the probe reloads the accessor pair. A thrown value goes to the enclosing handler and never enters the fallback.

## Inlining through a mutable name

```scheme
(inline predicate
  (guard %js-original? callee token)
  (miss %js-method-call code callee receiver arguments))
```

An `inline` rule proves identity. Its caller supplies the body in terms of saved operand names. The common emitter evaluates the target and all arguments once, checks the identity **after** those evaluations, then selects the body or the ordinary call. It charges either branch the effects of a guest call. The language adapter must establish that its body implements that function for the given arguments.

The [JS adapter](../coil-js/src/js/specialize.coil) uses the existing [integer predicate recognizer](../coil-js/src/js/numtests.coil) for an ordinary function declaration with one simple parameter. Its entire body must return a strict comparison of that parameter with an integer literal or a disjunction of such comparisons. The recognizer can turn the comparisons into a bit mask. The generated test also handles equal floating-point values and rejects non-numbers without coercing them.

At declaration time the compiler makes a weak pair keyed by the exact function being published. A missing or cleared pair fails the guard. Replacing the binding cannot keep the old object alive through the token. A proxy wrapping the original fails identity and runs its own call behavior. If argument evaluation replaces the global, the saved target still determines which body to execute. Tail positions keep their own calling convention. `--preserve-frames` skips this inlining.

## Contract boundaries

| Fact or value | Retained across |
| --- | --- |
| Checked layout | Same-layout writes and moving collection, provided its rooted owner is reloaded. Reshaping or calling unknown guest code invalidates it. |
| Contents of a slot | Only effects that cannot change it. An aliasing write invalidates this fact. |
| A value already read | Later writes to the original slot. Live object references must remain rooted. |
| Interior address | Only a region with no move, reshape or unknown guest call. Recompute it from a root after collection. |

[The flow checker](src/flow.coil) borrows the exact certified projection list. At a join it conservatively retains only matching proofs, with the effects of both edges. A guarded success joined with a miss cannot license another unchecked load. The Scheme emitter checks normal and exceptional exits. Scheme's existing compiler and runtime implement actual spills, reloads, and unwinding.

The [JS contract checker](../coil-js/engine/contracts.coil) reads the same cases as the frontend. It checks arity and the meaning and order of primitive operands, then traverses the [primitive expressions](../coil-js/engine/js.prims) that emit CIR. Only reviewed reads and computations are allowed on a hit. A learning guard may enter the private helper only on a miss. The contract trusts the implementations of these backend operations and the helper. It does not infer C++ semantics. [Negative checks](tools/refusals.py) alter private copies and require specific diagnostics.

## Direct CIR client

Depend on `dynamic-cir = { path = "../coil-dynamic/cir" }` to use the optional Stogir adapter. The main package and Scheme emitter have no Stogir dependency.

[The native example](tier/src/code.coil) builds both forms of the same projection. `dynamic-cir.fields/project!` takes the current CIR function, a batch, record and table layouts, the receiver and evidence SSA values, and a miss block. The receiver must be a valid record pointer. The guest supplies byte offsets adjusted for any pointer tag. A fixed plan takes an expected shape. A table plan takes a pointer to an immutable snapshot of validated offsets. Each index is shifted left by zero to three bits, with all low tag bits zero. The adapter checks static slot coverage. The guest must guarantee that learned indices are within the record and stay valid through the loads.

On return the current block is the success continuation. Use the returned list of SSA values and free the list when done. The caller emits the miss block, such as a call to its generic implementation. [The cost probe](tier/src/main.coil) uses a reserved nonnumeric sentinel for that experiment only. [The single-threaded site](tier/src/site.coil) owns admission, backoff and reclamation. It is separate from Coil's JIT and the JavaScript AOT runtime.
