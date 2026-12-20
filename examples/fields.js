function atLineStart(s) {
  const same = s.position === s.lineStart
  return [same, s.position, s.lineStart, s.line, s.line]
}
const record = {position: 7, lineStart: 7, line: 2}
console.log(JSON.stringify(atLineStart(record)))
