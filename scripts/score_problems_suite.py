#!/usr/bin/env python3
"""Create a private, unapproved synthetic regression readout from local captures."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import file_digest
import json
from pathlib import Path

from hdocsyngen.problems_adapters import adapt
from hdocsyngen.problems_pass import assess


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def summary(candidate, runners, output):
    manifest_path = candidate / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("synthetic") or manifest.get("reservation_check") != "checked":
        raise ValueError("Expected a checked synthetic candidate")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    results = {"schema": "synthetic_problems_private_readout.v1", "synthetic": True,
               "publication_status": "pending eval registration and exact sign-off",
               "manifest_sha256": digest(manifest_path), "readers": {}, "rows": []}
    collection = defaultdict(Counter)
    for run in runners:
        reader = run.name
        execution = run / "execution.jsonl"
        execution_rows = [json.loads(line) for line in execution.read_text(encoding="utf-8").splitlines()]
        status_by_id = {row["id"]: row for row in execution_rows}
        docs = manifest["documents"]
        if status_by_id.keys() != {row["id"] for row in docs} or len(execution_rows) != len(docs):
            raise ValueError(f"Incomplete or duplicate run roster for {reader}")
        results["readers"][reader] = {"version":(run/"version.txt").read_text().strip(),
                                      "execution_sha256":digest(execution)}
        with (output/f"{reader}.jsonl").open("w",encoding="utf-8") as per_file:
            for doc in docs:
                ident, fmt = doc["id"], doc["format"]
                prepared = f"references/{ident}.plan.json"
                reference = candidate/prepared
                if digest(reference) != doc["files"][prepared]:
                    raise ValueError(f"Reference hash changed: {ident}")
                rule = json.loads(reference.read_text(encoding="utf-8"))["pass_rule"]
                row = status_by_id[ident]
                if row["format"] != fmt:
                    raise ValueError(f"Reader format disagrees with manifest: {ident}")
                status = row["status"]
                record = {"id":ident,"format":fmt,"family":doc["family"],"reader_status":status}
                if status == "read":
                    file = row["file"]
                    if Path(file).name != file:
                        raise ValueError(f"Capture path escapes its run: {file}")
                    path = run/file
                    record["capture_sha256"] = digest(path)
                    try:
                        observed = adapt(reader,path,fmt)
                        result, reason = assess(rule,observed)
                    except (KeyError,TypeError,ValueError,IndexError) as error:
                        result,reason = "pending",f"adapter error: {type(error).__name__}"
                elif status == "unsupported":
                    result,reason = "unsupported","format unsupported"
                else:
                    result,reason = "fail","reader "+status
                record.update(result=result,reason=reason)
                per_file.write(json.dumps(record,ensure_ascii=False)+"\n")
                collection[doc["family"],fmt,reader][result] += 1
    for (family,fmt,reader), counts in sorted(collection.items()):
        results["rows"].append({"family":family,"format":fmt,"reader":reader,
                                "passed":counts["pass"],"failed":counts["fail"],
                                "unsupported":counts["unsupported"],"pending":counts["pending"],
                                "total":counts["pass"]+counts["fail"]})
    (output/"summary.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("readers",nargs="+",type=Path)
    args = parser.parse_args()
    args.readers = [p.resolve() for p in args.readers]
    if len({p.name for p in args.readers}) != len(args.readers):
        raise ValueError("Reader names must be unique")
    summary(args.candidate,args.readers,args.output)
