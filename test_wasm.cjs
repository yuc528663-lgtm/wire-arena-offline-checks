/* Zero-dependency host for the four-argument WireUnWired parser ABI. */
const fs = require("node:fs");
const assert = require("node:assert/strict");
const path = require("node:path");
const raw = fs.readFileSync(path.join(__dirname, "submission.wasm"));
const mod = new WebAssembly.Module(raw);
assert.equal(WebAssembly.Module.imports(mod).length, 0);
assert.ok(raw.length <= 256 * 1024);
const { memory, solve } = new WebAssembly.Instance(mod).exports;
assert.ok(memory.buffer.byteLength >= 131072);
assert.equal(solve.length, 4);
const buf = new Uint8Array(memory.buffer);
let calls = 0;
function run(text, start = 0, output = 65536) {
  const input = new TextEncoder().encode(text);
  assert.ok(start + input.length <= output);
  buf.set(input, start);
  const count = solve(start, input.length, output, 65536);
  assert.ok(count > 0 && count <= 65536);
  const obj = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(buf.slice(output, output+count)));
  calls++;
  for (const item of obj.issues) {
    assert.ok(Number.isInteger(item.row) && item.row >= 1 && item.row <= obj.row_count + 1);
    assert.ok(["error", "warning"].includes(item.severity));
    assert.ok(item.message.length && item.code.length);
  }
  return obj;
}
const codes = data => data.issues.map(t => [t.row,t.code]);
const h = "MPN,Manufacturer,Quantity,Reference Designators\n";
const dirty = h + 'AX,"ACME, Inc.",2,"R2,R3"\r\n' +
  'AX,Maker,1,R3\n' + ',Maker,0,C1\nBX,,1.5,V1\nXX,short\n';
const result = run(dirty);
assert.equal(result.row_count,5);
assert.deepEqual(codes(result), [
  [3,"REPEATED_MPN"],[3,"DUPLICATE_REFERENCE"],[4,"MISSING_MPN"],[4,"INVALID_QUANTITY"],
  [5,"MISSING_MANUFACTURER"],[5,"INVALID_QUANTITY"],[6,"FIELD_COUNT_MISMATCH"]
]);
assert.equal(result.issues[0].severity,"warning");
assert.deepEqual(run(dirty,17,92160),result);
assert.deepEqual(run(""),{issues:[],row_count:0});
assert.deepEqual(run(h),{issues:[],row_count:0});
assert.deepEqual(run(h+'AX,Maker,2,"R3 C1"\n'),{issues:[],row_count:1});
const alias = '\ufeffRefDes;Mfr P/N;MFG;QTY;Note\r\nA1;part;"ABC; Ltd.";1;"quoted ""text""\nline"\r\n';
assert.deepEqual(codes(run(alias+'a1;different;供货;3;\r\n')),[ [3,"DUPLICATE_REFERENCE"] ]);
assert.deepEqual(codes(run("Count\tP/N\tMaker\tRef\n2\tXY\tLab\tR1 R1")),[ [2,"DUPLICATE_REFERENCE"] ]);
for (const qty of ["-1","0","000","1.3","nan","", "2x","0.0"]) {
  assert.deepEqual(codes(run(h+"IC,parts,"+qty+",U1")), [[2,"INVALID_QUANTITY"]]);
}
for (const qty of ["01","00002","+5","1"," 12 "]) {
  assert.deepEqual(codes(run(h+"IC,parts,"+qty+",U1")), []);
}
assert.equal(solve(0,0,65536,2),0);
assert.equal(solve(0xffffffff,22,65536,32),0);
assert.equal(solve(0,0,0xffffffff,32),0);
let many = h;
for (let i=0;i<1300;i++)many += "Pn"+i+",MC,1,R"+i+"\n";
assert.deepEqual(run(many),{issues:[],row_count:1300});
assert.deepEqual(run(dirty),result);
console.log("PASS", calls, "BOM runs, 3 buffer guards,",raw.length,"bytes, 0 imports");
