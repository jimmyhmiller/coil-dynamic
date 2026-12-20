// These bases can change between the first and second read.
const events = []
function alias(o) {
  const a = arguments
  Object.defineProperty(o, "x", {get() {
    a[0] = {y: 6}
    events.push("retarget")
    return 2
  }})
  return o.x + o.y
}
function capture(o) {
  Object.defineProperty(o, "x", {get() {
    o = {y: 10}
    return 5
  }})
  return o.x + o.y
}
function short(o) {
  return [o.x && o.y, o.z || o.y, o.z ?? o.y]
}
function optional(o) { return o?.x + o?.y }
function receivers(o, q) { return o.x + q.y }
console.log(alias({y: 1}), capture({y: 1}))
console.log(short({x: 0, z: 4, get y() { throw new Error("skipped") }}).join(","))
console.log(optional(null), receivers({x: 2, y: 3}, {y: 42}), events.join(","))

// The same site can see an original declaration, a different function,
// a proxy, and a non-callable. Look up the function before calling read.
function testMarker(read) {
  const flag = marker(read())
  return flag
}
function marker(code) { return code === -1 || code === 0 || 32 === code || code === 300 }
const declared = marker
const tried = []
for (const n of [-1, -0, 32, 300, 32.1, NaN, Infinity, "32", 32n, null, {valueOf() { throw 1 }}]) {
  tried.push(testMarker(() => n))
}
tried.push(testMarker(() => {
  marker = function (v) { "use strict"; return this === undefined ? v + 7 : -1 }
  events.push("assigned")
  return 32
}))
tried.push(testMarker(() => { marker = declared; return 32 }))
marker = new Proxy(declared, {
  apply(target, receiver, args) {
    marker = target
    events.push("apply")
    return testMarker(() => args[0]) ? "nested" : "bad"
  }
})
tried.push(testMarker(() => 300))
try { testMarker(() => { throw "stop" }) } catch (e) { events.push(e) }
marker = null
try { testMarker(() => { events.push("read"); return -1 }) } catch (e) { events.push(e.name) }
marker = declared
tried.push(testMarker(() => 1))
console.log(tried.join(","), events.join(","))

// Neither a side effect nor a default parameter is a pure predicate.
function effectful(c) { return c === 0 || (events.push("body"), c === 1) }
function defaulted(c = 1) { return c === 1 }
console.log(effectful(1), defaulted(undefined), events.length)
