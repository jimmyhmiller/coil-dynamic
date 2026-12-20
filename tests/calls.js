const events = []
function invoke(o, arg) {
  const result = o.m(arg())
  events.push("returned")
  return result
}
function old(x) {
  events.push("old:" + this.tag)
  return x + this.bias
}
function replacement(x) {
  events.push("new:" + this.tag)
  return 2 * x
}
const row = {m: old, bias: 3, tag: "r"}
console.log(invoke(row, () => {
  events.push("arg")
  row.m = replacement
  return 7
}))
console.log(invoke(row, () => 4))
const target = {
  tag: "t", bias: 4,
  get m() { events.push("get"); return old }
}
console.log(invoke(target, () => {
  events.push("alloc")
  const live = []
  for (let n = 0; n < 35; n++) live.push({n})
  return live[34].n
}))
console.log(invoke({m: Math.abs}, () => -3))
console.log(invoke({m: old.bind({tag: "bound", bias: 2})}, () => 6))
console.log(invoke({m(...xs) { return xs.length }}, () => 6))
console.log(invoke({m(x, y) { return y === undefined ? x : 0 }}, () => 9))
console.log(invoke({m: new Proxy(old, {apply(fn, that, args) {
  events.push("apply")
  return args[0] + that.bias
}}), bias: 10}, () => 7))
for (const x of [
  {get m() { events.push("throws"); throw "lookup" }},
  {m: 17},
  {m(x) { events.push("body"); throw "call" }}
]) {
  try { invoke(x, () => { events.push("eval"); return 4 }) }
  catch (e) { events.push(e instanceof TypeError ? "noncallable" : e) }
}
try { invoke(row, () => { throw "arg threw" }) } catch (e) { events.push(e) }
console.log(events.join(","))

// The first read is complete before reading the argument, even when
// both method and operand reads are observably effectful.
function combined(o) { const y = o.m(o.x + o.y); return y }
events.length = 0
const box = {tag: "box", bias: 1,
  get m() { events.push("m"); return old },
  get x() { events.push("x"); return {valueOf() {
    events.push("convert")
    return 7
  }} },
  get y() { events.push("y"); return 2 }
}
console.log(combined(box), events.join(","))
function multi(o) {
  const a = o.none()
  const b = o.four(1, 2, 3, 4)
  return a + b
}
console.log(multi({none() { return 2 }, four(a,b,c,d) { return a + b + c + d }}))

// Keep the original receiver, saved method and first argument live
// while the second argument mutates the receiver and causes collections.
function withTwo(box, first, second) {
  const value = box.method(first(), second())
  return value
}
const saved = {token: 5}
const calls = []
const holder = {method(a, b) {
  calls.push("body")
  return this === holder && a === saved && b.n === 31
}}
const originalMethod = holder.method
function firstArg() {
  calls.push("one")
  return saved
}
function secondArg() {
  calls.push("two")
  holder.method = replacement
  const live = []
  for (let n = 0; n < 32; n++) live.push({n})
  return live[31]
}
console.log(withTwo(holder, firstArg, secondArg), calls.join(","))
holder.method = originalMethod
try { withTwo(holder, firstArg, () => { calls.push("throw"); throw saved }) }
catch (e) { console.log(e === saved, calls.join(",")) }
holder.method = function(a) { calls.push("arity"); return arguments[1].n + a.token }
console.log(withTwo(holder, firstArg, secondArg), calls.join(","))

// Calls outside the six-word host ABI (callee, this, four arguments).
// The first five-argument call replaces the target in the last argument.
function wide(o, last) {
  const result = o.wide(saved, 2, 3, 4, last())
  return result
}
function five(a, b, c, d, e) {
  calls.push("five")
  return [a === saved, this === holder, b, c, d, e.n].join(":")
}
holder.wide = five
function lastArg() {
  calls.push("last")
  holder.wide = replacement
  const keep = []
  for (let i = 0; i < 48; i++) keep.push({n: i})
  return keep[47]
}
calls.length = 0
console.log(wide(holder, lastArg), calls.join(","))
holder.wide = function(a) {
  calls.push("arguments")
  return [this === holder, a === saved, arguments.length, arguments[4].n].join(":")
}
console.log(wide(holder, lastArg), calls.join(","))
holder.wide = new Proxy(five, {apply(target, receiver, args) {
  calls.push("proxy")
  return Reflect.apply(target, receiver, args)
}})
console.log(wide(holder, lastArg), calls.join(","))
holder.wide = false
try { wide(holder, lastArg) } catch (e) { console.log(e.name, calls.join(",")) }
holder.wide = five
try { wide(holder, () => { throw saved }) } catch (e) { console.log(e === saved) }

function many(f) {
  const r = f(1, 2, 3, 4, saved, 6, 7, 8, 9)
  return r
}
function nine(a, b, c, d, e, f, g, h, i) {
  return e === saved && a+b+c+d+f+g+h+i
}
console.log(many(nine), many((...xs) => xs.length))
function falling(a,b,c,d,e,f,g,h,i) { throw e }
try { many(falling) } catch (e) { console.log(e === saved) }
