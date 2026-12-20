function add(o) {
  return o.x + o.y
}
const rows = JSON.parse('[{"x":10,"y":15},{"x":6,"y":1}]')
let sum = 0
for (let i = 0; i < 100; i++) sum += add(rows[i & 1])
console.log(sum)
