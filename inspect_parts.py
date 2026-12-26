"""Offline validators for devices, components and manufacturing records (Python 3.12)."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, DecimalException
from itertools import chain
import argparse
import csv
import json
import re
import sys

# Parse numbers independently of locale. Decimal avoids binary rounding at a boundary.
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[Ee][+-]?[0-9]+)?")
UTC_SECOND = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
COLUMNS = ["timestamp_utc","sensor_id","value","unit","quality"]
ALIASES = {
    "mpn": {"mpn", "mfrpn", "mfrpart", "mfrpartno", "mfrpartnumber", "mfgpn",
            "manufacturerpartno", "manufacturerpartnumber", "partnumber", "partno", "pn"},
    "manufacturer": {"manufacturer", "maker", "manufacturername", "mfr", "mfg", "manuf",
                     "supplier", "mfgr"},
    "quantity": {"quantity", "qty", "qnty", "count", "qtyperboard", "quantityperboard"},
    "refs": {"references", "designators", "ref", "refs", "refdes", "refdesig", "designator",
             "referencedesignators", "referencedesignator", "reference", "refdesignators"},
}


def issue(row, code, message, severity="error"):
    return dict(row=row, severity=severity, code=code, message=message)


def parse_time(text):
    if UTC_SECOND.fullmatch(text):
        try:
            return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            pass
    return None


def safe_load(fp, **kwargs):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("Duplicate key in JSON input")
            result[k] = v
        return result
    def invalid(_):
        raise ValueError("Unsupported JSON number")
    return json.load(fp, object_pairs_hook=unique, parse_constant=invalid, **kwargs)


def policy_from(fp):
    cfg = safe_load(fp, parse_float=Decimal)
    if not isinstance(cfg, dict) or not cfg:
        raise ValueError("Expected policy object keyed by sensor ID")
    for sensor, rule in cfg.items():
        if not sensor.strip() or sensor != sensor.strip() or not isinstance(rule,dict):
            raise ValueError("Invalid sensor policy")
        if (not isinstance(rule.get("unit"), str) or not rule["unit"].strip()
                or rule["unit"] != rule["unit"].strip()
                or any(type(rule.get(key)) not in (int, Decimal) for key in ("min", "max"))
                or rule["min"] > rule["max"] or type(rule.get("max_gap_seconds")) is not int
                or rule["max_gap_seconds"] < 0):
            raise ValueError("Invalid unit, range or gap in sensor policy")
    return cfg


def records(rows):
    for rec in rows:
        if rec:
            yield [x.strip() for x in rec]


def inspect_sensor(stream, cfg):
    rows = records(csv.reader(stream, strict=True))
    if next(rows, None) != COLUMNS:
        raise ValueError("Expected " + ",".join(COLUMNS))
    issues, count = [], 0
    seen = defaultdict(dict)
    latest = {}
    for row, fields in enumerate(rows, 2):
        count += 1
        if len(fields) != 5:
            issues.append(issue(row,"FIELD_COUNT_MISMATCH","Expected five columns"))
            continue
        ts, sid, value, unit, quality = fields
        t = parse_time(ts)
        rule = cfg.get(sid)
        if t is None:
            issues.append(issue(row,"INVALID_TIMESTAMP","Use a valid UTC second with suffix Z"))
        if rule is None:
            issues.append(issue(row,"UNKNOWN_SENSOR","Sensor has no policy"))
        try:
            reading = Decimal(value) if NUMBER.fullmatch(value) else None
        except (DecimalException, ValueError, OverflowError):
            # The exponent can exceed Decimal's platform range even for valid syntax.
            reading = None
        if reading is None or not reading.is_finite():
            issues.append(issue(row,"INVALID_VALUE","Expected a finite decimal reading"))
        elif rule and not rule["min"] <= reading <= rule["max"]:
            issues.append(issue(row,"OUT_OF_RANGE","Value outside inclusive policy bounds"))
        if rule and rule["unit"] != unit:
            issues.append(issue(row,"UNIT_MISMATCH","Reading unit differs from policy"))
        if t is not None and sid:
            prev = latest.get(sid)
            first = seen[sid].setdefault(t,row)
            if first != row:
                issues.append(issue(row,"DUPLICATE_TIMESTAMP",f"Same sensor and time as row {first}"))
            if prev is not None:
                gap = int((t-prev).total_seconds())
                if gap < 0:
                    issues.append(issue(row,"OUT_OF_ORDER","Time precedes latest event for sensor"))
                elif rule and gap > rule["max_gap_seconds"]:
                    issues.append(issue(row,"STALE_GAP",f"Gap of {gap} seconds exceeds policy","warning"))
            if prev is None or prev < t:
                latest[sid] = t
        if quality in ("BAD","UNCERTAIN"):
            issues.append(issue(row,"BAD_QUALITY","Quality flag is "+quality,"warning"))
        elif quality != "GOOD":
            issues.append(issue(row,"BAD_QUALITY","Unrecognized quality flag"))
    return dict(row_count=count, issues=issues)


def audit_case(case):
    """WU-BOM-004. Compare across rows, with each case fully independent."""
    if type(case.get("rows")) is not list or not isinstance(case["case_id"], str):
        raise ValueError("Invalid benchmark case")
    seen, issues = set(), set()
    for row in case["rows"]:
        qty = row["quantity"]
        if type(qty) is not int:
            raise ValueError("Expected an integer quantity")
        refs = [s.strip() for s in row["refs"].split(",") if s.strip()]
        if not row["mpn"].strip():
            issues.add("missing_mpn")
        if qty <= 0:
            issues.add("invalid_quantity")
        if qty != len(refs):
            issues.add("quantity_mismatch")
        if seen.intersection(refs):
            issues.add("duplicate_reference")
        if not refs:
            issues.add("missing_reference")
        seen.update(refs)
    return {"case_id":case["case_id"], "issues":sorted(issues)}


def audit(bundle):
    if isinstance(bundle,dict):
        bundle = bundle.get("data",bundle)
    cases = bundle["cases"] if isinstance(bundle, dict) else bundle
    answers = [audit_case(x) for x in cases]
    if len(answers)!=6 or len({x["case_id"] for x in answers})!=6:
        raise ValueError("Expected exactly six distinct cases")
    return {"benchmark_answers":answers}


def field_map(header):
    idx = {}
    for i, name in enumerate(header):
        normalized = re.sub("[^a-z0-9]","",name.lower())
        for role, group in ALIASES.items():
            if normalized in group:
                if role in idx:
                    raise ValueError("Ambiguous "+role+" columns")
                idx[role]=i
    return idx


def inspect_bom(fp):
    first = fp.readline()
    while first and not first.strip():
        first = fp.readline()
    if not first:
        return dict(row_count=0,issues=[])
    def rank(delim):
        try:
            cells=next(csv.reader([first],delimiter=delim))
        except csv.Error:
            return (-1,-1)
        return (len(field_map(cells)),len(cells))
    delim=max(",;\t",key=rank)
    rows=records(csv.reader(chain([first],fp),delimiter=delim,strict=True))
    header=next(rows)
    idx=field_map(header)
    if idx.keys()!=ALIASES.keys():
        raise ValueError("Expected MPN, Manufacturer, Quantity and Reference Designators columns")
    count, issues, parts, refs = 0, [], {}, {}
    for row,fields in enumerate(rows,2):
        count += 1
        if len(fields)!=len(header):
            issues.append(issue(row,"FIELD_COUNT_MISMATCH","Column count does not match header"))
            continue
        mpn, maker, qty, names = (fields[idx[k]] for k in ALIASES)
        if not mpn:
            issues.append(issue(row,"MISSING_MPN","Missing part number"))
        elif parts.setdefault(mpn, row)!=row:
            issues.append(issue(row,"REPEATED_MPN",f"Part also occurs on row {parts[mpn]}","warning"))
        if not maker:
            issues.append(issue(row,"MISSING_MANUFACTURER","Missing manufacturer","warning"))
        if not re.fullmatch(r"[+]?[0-9]*[1-9][0-9]*",qty):
            issues.append(issue(row,"INVALID_QUANTITY","Use a positive integer"))
        for ref in re.findall(r"[^\s,;]+",names):
            k=ref.upper()
            if k in refs:
                issues.append(issue(row,"DUPLICATE_REFERENCE",f"{k} already on row {refs[k]}"))
            else:
                refs[k]=row
    return dict(row_count=count,issues=issues)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("bom","audit","sensor"))
    p.add_argument("file")
    p.add_argument("--policy")
    args=p.parse_args()
    try:
        with open(args.file,encoding="utf-8-sig",newline="") as f:
            if args.mode=="sensor":
                if not args.policy:
                    p.error("sensor needs --policy")
                with open(args.policy,encoding="utf-8-sig") as policy:
                    report=inspect_sensor(f,policy_from(policy))
            elif args.mode=="bom":
                report=inspect_bom(f)
            else:
                report=audit(safe_load(f))
    except (ValueError,ArithmeticError,csv.Error,KeyError,TypeError,AttributeError,OSError) as e:
        print("Rejected input ("+type(e).__name__+")",file=sys.stderr)
        return 2
    print(json.dumps(report,separators=(",",":"),allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
