// The first comparison uses a predicted layout. Keep the other reads
// live so that the existing JS predictor has a real candidate.
function inspect(s) {
  const same = s.position === s.lineStart
  return [same, s.position, s.lineStart, s.line, s.line]
}
const row = {position: 7, lineStart: 7, line: 2}
function show(value) { console.log(JSON.stringify(value)) }
show(inspect(row))
row.position = "7"
show(inspect(row))
show(inspect({line: 1, lineStart: 2, position: 3}))

// Same ordered keys, but the object grows past inline capacity.
const wide = {position: 4, lineStart: 5, line: 1}
for (let i = 0; i < 80; i++) wide["field" + i] = i
show(inspect(wide))

const events = []
let n = 0
const observed = {
  get position() { events.push("p"); return ++n },
  get lineStart() { events.push("s"); return n },
  line: 2
}
show(inspect(observed))
show(events)
const proto = {
  get position() {
    events.push(this === child ? "receiver" : "wrong receiver")
    this.lineStart++
    return 5
  }
}
const child = Object.create(proto)
child.lineStart = 4
child.line = 10
show(inspect(child))
show(events)
events.length = 0
show(inspect(new Proxy(row, {get(target, key) {
  events.push(key)
  return target[key]
}})))
show(events)
events.length = 0
try {
  inspect({
    get position() { events.push("first"); throw "stop" },
    get lineStart() { events.push("second"); return 2 }
  })
} catch (e) { events.push(e) }
show(events)

// The first result must stay rooted across allocations in a getter.
const object = {field: 1}
const collecting = {
  position: object,
  get lineStart() {
    const objects = []
    for (let i = 0; i < 20; i++) objects.push({i})
    return objects[19].i === 19 ? object : null
  },
  line: 4
}
show(inspect(collecting))

// Different names and ordinals, same rule. Both getter and conversion
// can call the guest. An arithmetic exit must not repeat either read.
function total(r) {
  const sum = r.debit + r.credit
  return [sum, r.debit, r.credit, r.tax, r.tax]
}
const invoice = {credit: 7, tax: 2, debit: 3}
show(total(invoice))
invoice.debit = "3"
show(total(invoice))
invoice.debit = 9007199254740991
show(total(invoice))
invoice.debit = 0.5
show(total(invoice))
events.length = 0
const amount = {valueOf() { events.push("convert"); return 1 }}
show(total({
  get debit() { events.push("debit"); return amount },
  get credit() { events.push("credit"); return 2 },
  tax: 5
}))
show(events)
