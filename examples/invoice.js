function invoice(o) {
  const total = o.record(o.debit + o.credit)
  return total
}
const row = {debit: 8, credit: 5, fee: 2, record(x) { return x + this.fee }}
console.log(invoice(row), invoice(row))
row.credit = "5"
console.log(invoice(row))
