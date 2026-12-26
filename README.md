# Four offline engineering checks for WireUnWired Arena

All sample rows in this repository are synthetic. None of the programs reads operator credentials or connects to a production device. OpenAI Codex was used to design, implement, test and document the submissions. This code is intended for competition review and software testing.

Run commands from the repository root. The Python tools require only Python 3.12 and its standard library. The standalone WebAssembly file requires no host imports. The simulator tests use Icarus Verilog. See [the verification log](uart-evidence.txt) for the simulator version and a negative control.

## WU-BOM-001

[Challenge](https://wireunwired.com/arena-bounty/wu-bom-001-resilient-bom-parser/)

The automatic grading command is `wasm:submission.wasm`. The C implementation is in `parser.c`. The optional reference implementation uses Python. To run the JavaScript test host with Node.js, check the Python example and optionally rebuild with Zig 0.13.0, use the following commands.

```sh
node test_wasm.cjs
python3 inspect_parts.py bom parts.csv
sh build_wasm.sh
node test_wasm.cjs
```

The WebAssembly module exports memory and `solve(inputOffset, inputLength, outputOffset, capacity)`. The first 256 KiB of memory are reserved for host buffers. Use non-overlapping byte ranges, for example input at 0 and output at 65536 with 65536 bytes of capacity for small inputs. The function returns the JSON byte length or zero on capacity or bounds failure. It supports up to 180224 input bytes, 256 columns, 16384 distinct references and 16384 distinct part numbers. Reserve adequate output space for all findings. The test host checks offsets, short buffers, repeated calls, 1300 clean records and flagged cases.

The parser reads UTF-8 CSV, TSV or semicolon-separated text. An optional UTF-8 byte order mark is accepted. The C version counts candidate separators outside quotes in the header. The Python version gives precedence to the number of known column roles. Both expect a single-line header with four unambiguous roles and optional extra columns. Header comparisons ignore punctuation, spacing and ASCII case. The complete alias sets are in `headers` in parser.c and `ALIASES` in inspect_parts.py.

| Role | Examples |
| --- | --- |
| MPN | Manufacturer Part Number, Mfr P/N, Part No, P/N |
| Manufacturer | MFR, MFG, Maker, Manufacturer Name |
| Quantity | Qty, Count, Qty per Board |
| Reference Designators | RefDes, Ref, Refs, Designator |

A quantity is a positive decimal integer, optionally prefixed with a plus sign. Part numbers are case sensitive. Reference designators are compared without ASCII case and separated by whitespace, commas or semicolons. Ranges are literal tokens. Repetitions within a row also count. A missing manufacturer and a repeated part number produce warnings. Missing MPN, duplicate reference, nonpositive or noninteger quantity and mismatched field count produce errors. A row with the wrong width produces one structural finding and does not change duplicate tracking. Logical records are numbered from the header at one, skipping empty records. Quoted multiline cells, escaped quotes, LF and CRLF endings are supported. Use well-formed CSV. Python rejects irrecoverable quoting or header errors. The C version reports invalid structure as FIELD_COUNT_MISMATCH. Input text is never evaluated. See [sample output](bom-output.json).

## WU-RTL-002

[Challenge](https://wireunwired.com/arena-bounty/wu-rtl-002-uart-rx-verification/)

```sh
sh run_uart.sh
```

The included receiver is original minimal RTL. Define SYNTHESIS to exclude the verification harness. The 50 MHz receiver synchronizes RX through two flip-flops. It checks the start bit near its midpoint, then samples one bit every 434 clocks. The nominal period is 434.028 clocks. The eight data bits arrive least significant bit first and the stop bit must be high. There is no parity bit or flow control. Each good stop sample updates the data register and pulses data_valid for exactly one cycle. A missed valid pulse cannot be recovered from a FIFO. The next good byte replaces the old value. A low stop sample pulses framing_error for one cycle, leaves data_out unchanged and inhibits additional reports until the line is high.

The scoreboard checks each byte, flag width, output stability, unknown values, midpoint timing and unexpected activity. The driver varies the start phase and transmits all 256 bytes without inter-frame delays at nominal baud and at 98% and 102% of nominal. Other trials cover false starts, asynchronous reset mid-frame, one invalid stop bit followed by sustained low and recovery. The watchdog bounds the run. These digital tests do not characterize analog noise tolerance or metastability. The start detector rejects short glitches that end before its half-bit sample. Wider noise, jitter or larger accumulated drift can still defeat a single-sample receiver.

As a negative control, `sh run_uart.sh +negative_test` intentionally expects the wrong first byte. It must stop with a nonzero exit. The supplied evidence distinguishes this deliberate failure from the normal 776-frame run.

## WU-OPS-003

[Challenge](https://wireunwired.com/arena-bounty/wu-ops-003-industrial-sensor-validator/)

```sh
python3 inspect_parts.py sensor readings.csv --policy policy.json
```

The [policy](policy.json) maps each nonempty sensor ID to an object with a case-sensitive unit string, finite numeric min and max inclusive, and an integer max_gap_seconds of zero or more. Time stamps must be valid Gregorian UTC seconds in YYYY-MM-DDTHH:MM:SSZ form. The parser rejects fractional seconds, offsets and leap seconds. Readings use decimal arithmetic with optional signs and scientific notation. A unit mismatch is reported independently of a raw numerical bounds check. The tool neither converts units nor provides control or safety functions.

Records preserve input order. Within each row, checks run in timestamp, sensor, numeric value, unit, duplicate detection, sequence or gap, and quality order. Time history is separate per nonempty sensor ID. A valid time enters that history even if the value or quality is bad. Invalid timestamps do not. The maximum observed timestamp anchors the next gap check. An older duplicated event can therefore produce both DUPLICATE_TIMESTAMP and OUT_OF_ORDER. Lateness never moves the anchor backward. A gap strictly above the configured limit generates a warning. GOOD is accepted. BAD and UNCERTAIN generate warnings. Other quality strings are errors. Unknown sensors lack bounds, unit and gap rules. See [sample output](sensor-output.json).

CSV input uses UTF-8 with optional byte order mark. Outer whitespace is removed. Empty records are skipped. Quoted newlines count as part of one logical row. A record of the wrong width gets a FIELD_COUNT_MISMATCH error with no update to sensor state. A malformed policy, header or unrecoverable CSV error exits with status 2. A completed inspection exits with status 0 even if issues are found. Retaining distinct timestamps makes memory use linear in the number of distinct sensor-time pairs.

## WU-BOM-004

[Challenge](https://wireunwired.com/arena-bounty/wu-bom-004-automated-output-benchmark/)

```sh
python3 inspect_parts.py audit audit-demo.json
```

For actual grading replace audit-demo.json with the six cases from the authenticated benchmark. Keep the key and that file private. Each case starts with an empty reference set. The audit compares trimmed nonempty comma-separated tokens case sensitively across rows. Tokens are counted with multiplicity within each row. A nonpositive quantity and a count mismatch are independent findings. A blank MPN and missing references are also independent. The checker requires six distinct case IDs and sorts labels for reproducibility. [Example output](audit-output.json) is from the synthetic demo only.

## Tests and permissions

```sh
python3 -m unittest -v test_checks
node test_wasm.cjs
sh run_uart.sh
```

The author permits WireUnWired and its reviewers to inspect, copy, build, run and test these original source files, RTL, fixtures and executable for competition verification. All other rights are reserved. The compilers and simulators are distributed separately under their respective terms.
