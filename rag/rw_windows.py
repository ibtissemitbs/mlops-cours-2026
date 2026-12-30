"""Read the two most recent scenario periods from the history endpoint."""
import json
import subprocess
import sys
from pathlib import Path
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[1]

from threading import Lock
from collections import OrderedDict
cache = OrderedDict()
mutex = Lock()


def get_stats(payloads):
    if not payloads:
        return {}
    version = tuple((ROOT/f).stat().st_mtime_ns for f in
                    ("params.yaml","maintenance/check_drift.py","src/detect_drift.py"))
    keys = {mid:(json.dumps(rows,sort_keys=True),version) for mid,rows in payloads.items()}
    with mutex:
        missing = {mid:payloads[mid] for mid,key in keys.items() if key not in cache}
        if missing:
            result = subprocess.run([str(ROOT/".venv/bin/python"),"-m","rag.rw_windows"],
                        cwd=ROOT,input=json.dumps(missing),text=True,capture_output=True,
                        timeout=25,check=True)
            for mid,value in json.loads(result.stdout).items():
                cache[keys[mid]]=value
        out={mid:cache[k] for mid,k in keys.items()}
        for key in keys.values():
            cache.move_to_end(key)
        while len(cache)>250:
            cache.popitem(last=False)
        return out


def delay(machine):
    return ((int(machine[1:])-1)//10)*6 if machine[1:].isdigit() and machine.endswith(('9','0')) else 0


def windows(rows, total, machine):
    offset = delay(machine)
    elapsed = total - offset
    if elapsed <= 0:
        return []
    index = (elapsed - 1) // 60
    periods = []
    for number in (index, index-1):
        if number < 0:
            continue
        start = offset + number * 60 - (total-len(rows))
        if start < 0:
            continue
        sample = rows[start:start+60]
        item = dict(number=number+1, start=start, size=len(sample), stats=None)
        if len(sample) >= 48:
            try:
                item["stats"]=get_stats({machine:[r["features"] for r in sample[:12]+sample[36:48]]})[machine]
            except (OSError, ValueError, subprocess.SubprocessError):
                item['error'] = True
        periods.append(item)
    return periods


if __name__ == "__main__":
    import yaml
    from maintenance.check_drift import compare_windows
    raw=json.load(sys.stdin)
    settings=yaml.safe_load((ROOT/"params.yaml").read_text())["drift"]
    out={}
    for mid,rows in raw.items():
        result=compare_windows(rows[:12],rows[12:],settings["ks_alpha"],settings["psi_threshold"])
        out[mid]=dict(results=result,alpha=settings["ks_alpha"],psi=settings["psi_threshold"])
    print(json.dumps(out,allow_nan=False))
