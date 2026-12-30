"""RotorWatch V3 · consultation locale, aucune commande de déploiement."""
import json, time, os, math, subprocess, threading
from concurrent.futures import ThreadPoolExecutor
from urllib.request import build_opener,ProxyHandler,Request
from urllib.error import HTTPError
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Request as Incoming

router=APIRouter()
HTTP=build_opener(ProxyHandler({}))
def probe_kfp():
    notes=[]
    for prefix in ("","/pipeline"):
        for suffix in ("/apis/v2beta1/healthz","/apis/v1beta1/healthz","/apis/v2beta1/pipelines?page_size=1"):
            path=prefix+suffix
            try:
                with HTTP.open("http://127.0.0.1:8080"+path,timeout=1.5) as res:
                    raw=res.read(200000)
                try:
                    obj=json.loads(raw)
                except ValueError:
                    notes.append(path+" : hors JSON")
                    continue
                keys={"build_tag","buildTag","commit_sha","commitSha","multi_user","multiUser","api_server_ready","apiServerReady","pipelines","total_size","totalSize"}
                if isinstance(obj,dict) and keys.intersection(obj) and not obj.get("error"):
                    if obj.get("api_server_ready",obj.get("apiServerReady",True)) is False:
                        return False,path+" : serveur non prêt"
                    return True,path
                notes.append(path+" : structure inconnue")
            except HTTPError as exc:
                notes.append(path+" : HTTP "+str(exc.code))
            except OSError:
                notes.append(path+" : inaccessible")
                break
    return False," | ".join(notes)

def fetch(port,path,headers=None):
    req=Request("http://127.0.0.1:"+str(port)+path,headers=headers or {})
    with HTTP.open(req,timeout=2) as response:
        return json.loads(response.read(2000000))

def query(expr):
    return fetch(9090,"/api/v1/query?"+urlencode({"query":expr}))["data"]["result"]

def num(x):
    v=float(x)
    return v if math.isfinite(v) else None

def one(expr):
    rows=query(expr)
    return num(rows[0]["value"][1]) if len(rows)==1 else None

prod='{namespace="scoring",job="monitoring/scoring-api"}'
def versions():
    return [dict(version=m.get("model_version"),api=m.get("api_version"),threshold=m.get("threshold"))
            for m in (x["metric"] for x in query("max by(model_version, api_version, threshold) (ml_model_info"+prod+")"))]

def trend():
    end=int(time.time())
    expr="sum(rate(ml_predictions_total"+prod+"[5m]))*60"
    rows=fetch(9090,"/api/v1/query_range?"+urlencode(dict(query=expr,start=end-1800,end=end,step=60)))["data"]["result"]
    return [[t,num(v)] for t,v in rows[0]["values"]] if len(rows)==1 else []

def registry():
    host=os.getenv("SCORING_API_HOST","scoring-model-predictor.scoring.example.com")
    m=fetch(30080,"/metadata",{"Host":host})["model"]
    rid=m.get("run_id")
    if not rid:
        return None
    run=fetch(5000,"/api/2.0/mlflow/runs/get?"+urlencode({"run_id":rid}))["run"]
    if run["info"]["run_id"]!=rid:
        return None
    metrics={i["key"]:num(i["value"]) for i in run["data"].get("metrics",[])
             if any(k in i["key"].lower() for k in ("auc","precision","recall","f1","accuracy"))}
    return dict(version=m.get("model_version"),metrics=metrics,run=rid[:10])

def gitops():
    cmd=["kubectl","--context","kind-mlops-lab","-n","argocd","get","applications.argoproj.io","-o","json"]
    apps=json.loads(subprocess.check_output(cmd,timeout=4,stderr=subprocess.DEVNULL))["items"]
    return [[a["metadata"]["name"],a["status"]["sync"]["status"],a["status"]["health"]["status"]]
            for a in apps if a["metadata"]["name"] in ("scoring-prod","scoring-staging")]

def hook():
    for port in (8095,8096):
        try:
            x=fetch(port,"/health")
            if x["status"]=="ok" and isinstance(x["busy"],bool):
                return dict(port=port,busy=x["busy"],run=x["last_run_id"])
        except (OSError,ValueError,KeyError,TypeError):
            continue

def phoenix():
    return any(p["name"]=="rag-mlops" for p in fetch(6006,"/v1/projects")["data"])

def drift():
    return [[r["metric"].get("job",""),r["metric"].get("instance",""),num(r["value"][1])]
            for r in query("ml_drift_share")][:10]

def safe(fn):
    try:
        return fn()
    except Exception:
        return None

lock=threading.Lock()
cache={}
@router.get("/operations/supervision")
def overview(request:Incoming):
    if not request.client or request.client.host not in ("127.0.0.1","::1"):
        raise HTTPException(403,"Consultation locale uniquement")
    with lock:
        if time.time()-cache.get("at",0)<12:
            return dict(cache)
        tasks=dict(models=versions,total=lambda:one("sum(ml_predictions_total"+prod+")"),
                   trend=trend,drift=drift,mlflow=registry,argo=gitops,phoenix=phoenix,
                   grafana=lambda:fetch(3000,"/api/health")["database"]=="ok",
                   kfp=probe_kfp,hook=hook,
                   p95=lambda:one("histogram_quantile(0.95,sum by(le)(rate(ml_inference_latency_seconds_bucket"+prod+"[5m])))"))
        with ThreadPoolExecutor(max_workers=10) as pool:
            cache.update(zip(tasks,pool.map(safe,tasks.values())))
        cache["at"]=time.time()
        return dict(cache)
