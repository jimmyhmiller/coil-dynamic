const events = []
function read(o) {
  const result = o.answer
  return result
}
function repeat(o) { console.log(read(o), read(o)) }
class Base {
  get answer() {
    events.push("base:" + this.n)
    return this.n + 1
  }
}
class Derived extends Base {}
const d = new Derived()
d.n = 4
repeat(d)
Object.defineProperty(Base.prototype, "answer", {get() {
  events.push("replace:" + this.n)
  return this.n + 10
}, configurable: true})
repeat(d)
Object.defineProperty(Derived.prototype, "answer", {value: 12, configurable: true})
repeat(d)
delete Derived.prototype.answer
repeat(d)
Object.defineProperty(d, "answer", {value: 17, configurable: true})
repeat(d)
delete d.answer
repeat(d)
class Other {
  get answer() {
    events.push("other:" + this.n)
    return this.n - 1
  }
}
Object.setPrototypeOf(Derived.prototype, Other.prototype)
repeat(d)
const b = new Base()
b.n = 6
repeat(b)
const alt = Object.create(Other.prototype)
alt.n = 10
repeat(alt)
const x = {n: 2, get answer() { events.push("x"); return this.n * 3 }}
const y = {n: 5, get answer() { events.push("y"); return this.n * 4 }}
repeat(x)
repeat(y)
Object.defineProperty(y, "answer", {get() {
  const before = this.n
  events.push("outer")
  const value = read(x)
  const keep = []
  for (let i = 0; i < 32; i++) keep.push({i})
  return before + value + keep[30].i
}})
repeat(y)
Object.defineProperty(y, "answer", {get() {
  events.push("throw")
  throw this
}})
for (let i = 0; i < 2; i++) {
  try { read(y) } catch (err) { console.log(err === y) }
}
const shadow = {set answer(v) { events.push("set") }}
repeat(shadow)
const proxied = new Proxy(b, {get(o, k, receiver) {
  events.push("proxy:" + k)
  return Reflect.get(o, k, receiver)
}})
repeat(proxied)
const intermediate = new Proxy(Other.prototype, {get(o, k) {
  events.push("proto:" + k)
  return 81
}})
Object.setPrototypeOf(Derived.prototype, intermediate)
repeat(d)
delete Base.prototype.answer
repeat(b)
console.log(events.join(","))

// Data entries and getter entries share a site. Undefined and false
// are cached JS values and must never request a second lookup.
const parent = {}
const child = Object.create(parent)
const leaf = Object.create(child)
for (const v of [false, undefined, "", 0, null]) {
  Object.defineProperty(parent, "answer", {value: v, configurable: true})
  repeat(leaf)
}
Object.defineProperty(parent, "answer", {get() { return this.value }, configurable: true})
leaf.value = 32
repeat(leaf)
Object.defineProperty(parent, "answer", {value: 6, configurable: true})
repeat(leaf)
Object.defineProperty(child, "answer", {get() { return this.value + 1 }, configurable: true})
repeat(leaf)
Object.setPrototypeOf(leaf, null)
repeat(leaf)
try { read(null) } catch (err) { console.log(err.name) }
