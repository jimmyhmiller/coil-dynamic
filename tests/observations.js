function add(o) { return o.x + o.y }
function sum(o) { return o.x + o.y }
function both(o) { return o.x === o.y }
function changing(o) { return o.x + o.y }
function getter(o) { return o.x + o.y }
function empty(o) { return o.x === o.y }
function reenter(o) { return o.x + o.y }

const normal = JSON.parse('{"x":4,"y":9}')
console.log(add(normal), add(normal))
normal.x = "a"
console.log(add(normal))
normal.x = 2
normal.y = -0
console.log(add(normal))
normal.x = -0
console.log(1 / add(normal))
normal.x = 9007199254740991
normal.y = 2
console.log(add(normal))
normal.x = 2n
normal.y = 8n
console.log(String(add(normal)))
normal.y = 1
try { add(normal) } catch (e) { console.log(e.name) }

const wide = {x: 1, y: 2}
for (let j = 0; j < 50; j++) wide["p"+j] = j
console.log(sum(wide), sum(wide))
const even = {x: 10, y: 3}
const odd = {y: 5, x: 7}
for (let k = 0; k < 10; k++) console.log(changing(k % 2 ? odd : even))
console.log(both(even), both(even))
delete even.y
console.log(both(even))
even.y = 10
console.log(both(even), both(even))

const log = []
const receiver = {x: 1, y: 2}
console.log(getter(receiver), getter(receiver))
Object.defineProperty(receiver, "x", {
  get() { log.push("x"); this.y = 5; return 3 }
})
console.log(getter(receiver))
console.log(getter(new Proxy(receiver, {get(target, key) {
  log.push(key)
  return target[key]
}})))
console.log(log.join(""))
const prototype = {}
const miss = Object.create(prototype)
console.log(empty(miss))
prototype.y = 1
console.log(empty(miss))
try { empty(null) } catch (e) { console.log(e.name) }

const first = {x: 3, y: 7}
const second = {y: 9, x: 5}
console.log(reenter(first), reenter(first))
console.log(reenter({
  get x() { return reenter(second) },
  get y() { return reenter(first) }
}))
console.log(reenter(second), reenter(first))
