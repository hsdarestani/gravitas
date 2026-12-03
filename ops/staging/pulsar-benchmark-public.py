"""Fixed matched public benchmark. No retries; quota failures stop the run."""
import json, sys, time, urllib.request, urllib.error
from pathlib import Path
origin="https://staging.graviquest.com"
old=json.loads(Path("candidate/qa/pulsar/published-conversations.json").read_text())["conversations"]
cases=[{"id":f"old-{i}","message":old[i]["question"],"page":old[i]["page"],"section":old[i]["section"]} for i in [0,19,22,4,5,7,11,13,24,25]]
cases += [
    {"id":"site-alias","message":"what is this website purpose?","page":"/site","section":""},
    {"id":"fa","message":"چطور بفهمیم یک ارجاع از ادعای پژوهش پشتیبانی می‌کند؟","page":old[5]["page"],"section":"sources","locale":"fa"},
    {"id":"de","message":"Warum sind echte DOI keine Garantie für belastbare Aussagen?","page":old[5]["page"],"section":"sources","locale":"de"},
]
rows=[]
out=Path(sys.argv[1])
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
opener=urllib.request.build_opener(NoRedirect())
for case in cases:
    time.sleep(9)
    payload={k:v for k,v in case.items() if k!="id"}
    payload.setdefault("locale","en")
    req=urllib.request.Request(origin+"/api/pulsar/ask/",data=json.dumps(payload,ensure_ascii=False).encode(),headers={"Content-Type":"application/json","Origin":origin,"Referer":origin+"/site"})
    start=time.monotonic()
    try:
        try:
            with opener.open(req,timeout=60) as response:
                code=response.status
                data=json.load(response)
        except urllib.error.HTTPError as error:
            code=error.code
            try: data=json.load(error)
            except ValueError: data={}
        row={**case,"http":code,"ms":round((time.monotonic()-start)*1000),"ok":data.get("ok"),"provider":data.get("provider"),"reply":data.get("reply"),"links":data.get("links"),"metrics":data.get("metrics"),"error":data.get("error")}
    except (OSError,ValueError) as error:
        row={**case,"ok":False,"error":type(error).__name__,"ms":round((time.monotonic()-start)*1000)}
    rows.append(row)
    out.write_text(json.dumps(rows,ensure_ascii=False,indent=2))
    print("BENCH_ROW "+json.dumps(row,ensure_ascii=False),flush=True)
    if row.get("http")==429 or row.get("error") in ("cloudflare_ai_quota_exhausted","staging_ai_budget_exhausted","staging_cloudflare_rate_limited"): break
print("BENCH_PUBLIC_RESULT "+json.dumps({"attempted":len(rows),"ok":sum(x.get("ok") is True for x in rows),"planned":len(cases)}))
if len(rows)!=len(cases) or any(x.get("ok") is not True or x.get("provider")=="fallback" for x in rows): sys.exit(1)
