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
