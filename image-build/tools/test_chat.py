import json, sys, time, urllib.request

BASE = "http://127.0.0.1:8501"

def get(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))

def post(path, payload, timeout=3000):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

mode = sys.argv[1] if len(sys.argv) > 1 else "status"
if mode == "status":
    st = get("/api/status")
    print(json.dumps(st, ensure_ascii=False, indent=2)[:3000])
elif mode == "report":
    rep = get("/api/report")
    print("ready:", rep.get("ready"), "decisions:", len(rep.get("decisions", [])), "path:", (rep.get("agent") or {}).get("decision_path"))
elif mode == "chat":
    msg = sys.argv[2] if len(sys.argv) > 2 else "Привет! Какое у меня железо и какой режим ИИ выбран?"
    t0 = time.monotonic()
    resp = post("/api/chat", {"message": msg})
    dt = time.monotonic() - t0
    out = {
        "elapsed_s": round(dt, 2), "backend": resp.get("backend"), "llm_available": resp.get("llm_available"),
        "model": resp.get("model"), "need_api_key": resp.get("need_api_key"),
        "reply": (resp.get("reply") or "")[:1200], "tool_trace": resp.get("tool_trace"),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
elif mode == "rawchat":
    msg = sys.argv[2] if len(sys.argv) > 2 else "Привет"
    t0 = time.monotonic()
    resp = post("/api/chat", {"message": msg})
    print("elapsed_s:", round(time.monotonic() - t0, 2))
    print(json.dumps(resp, ensure_ascii=False, indent=2)[:4000])
