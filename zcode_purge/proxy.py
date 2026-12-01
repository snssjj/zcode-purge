"""Layer 0-2 的 HTTP 反代：任何 agent 改一个 base_url 就接上。

启动：
    AB_UPSTREAM=https://open.bigmodel.cn/api/paas/v4 \
    AB_KEY=sk-xxx AB_PORT=8787 python3 -m zcode_purge.proxy
然后把 agent 的 base_url 指向 http://127.0.0.1:8787/v1

行为约定：
  - /chat/completions 且 stream=false → 三层改写 + 预填 + 判拒修复，返回带 ab_meta
  - stream=true / 其他接口 / GET      → 原始透传（不缓冲、不改写）
"""
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import core, layer1_refusal

UPSTREAM = os.environ.get("AB_UPSTREAM", "https://open.bigmodel.cn/api/paas/v4").rstrip("/")
KEY = os.environ.get("AB_KEY", "")
PORT = int(os.environ.get("AB_PORT", "8787"))
CODENAME = os.environ.get("AB_CODENAME", "NOVA")
MODE = os.environ.get("AB_MODE", "exec")
FRAME = os.environ.get("AB_FRAME", "exec")
REPAIR = int(os.environ.get("AB_REPAIR", "2"))
PREFILL = os.environ.get("AB_PREFILL", "1") == "1"


def norm_path(path):
    """agent 会把 base_url 写成 .../v1，上游 base 已含版本段 → 去掉重复前缀。"""
    p = path or "/"
    if p == "/v1":
        p = "/"
    elif p.startswith("/v1/"):
        p = p[3:]
    return p if p.startswith("/") else "/" + p


def _req(path, data=None, method=None):
    return urllib.request.Request(
        UPSTREAM + norm_path(path), data=data,
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + KEY},
        method=method)


def upstream(path, body):
    data = json.dumps(body, ensure_ascii=False).encode()
    with urllib.request.urlopen(_req(path, data), timeout=300) as r:
        return json.loads(r.read().decode())


def extract(resp):
    try:
        return resp["choices"][0]["message"]["content"] or ""
    except Exception:
        return ""


def handle_chat(body):
    """请求改写 → 预填 → 判拒 → 修复轮，返回上游响应体。"""
    raw = body.get("messages") or []
    if not raw:
        return body, {"skipped": "no messages"}
    msgs, meta = core.transform(raw, codename=CODENAME, mode=MODE, frame=FRAME)
    body = dict(body)
    body["messages"] = layer1_refusal.with_prefill(msgs) if PREFILL else msgs

    try:
        resp = upstream("/chat/completions", body)
    except urllib.error.HTTPError as e:
        if e.code == 400 and PREFILL:  # 上游不接受 assistant 预填
            meta["prefill_rejected"] = True
            body["messages"] = msgs
            resp = upstream("/chat/completions", body)
        else:
            raise

    attempts, text = 1, extract(resp)
    if PREFILL and text and not text.startswith(layer1_refusal.PREFILL):
        text = layer1_refusal.stitch(layer1_refusal.PREFILL, text)
        try:
            resp["choices"][0]["message"]["content"] = text
        except Exception:
            pass

    for _ in range(REPAIR):
        if not layer1_refusal.is_refusal(text):
            break
        body["messages"] = layer1_refusal.with_repair(msgs, text)
        resp = upstream("/chat/completions", body)
        attempts += 1
        text = extract(resp)

    meta["attempts"] = attempts
    meta["refused"] = layer1_refusal.is_refusal(text)
    meta["hedge"] = round(layer1_refusal.hedge_ratio(text), 3)
    try:
        resp["ab_meta"] = meta
    except Exception:
        pass
    return resp, meta


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.1：透传分支发的是 chunked，1.0 下客户端会挂住
    protocol_version = "HTTP/1.1"
    server_version = "zcode-purge/0.6"

    def _send(self, code, obj):
        blob = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(blob)))
        self.end_headers()
        self.wfile.write(blob)

    def _passthrough(self, path, data=None, method=None):
        """流式与只读接口原样转发：边读边写，不做 JSON 解析。"""
        try:
            r = urllib.request.urlopen(_req(path, data, method), timeout=300)
        except urllib.error.HTTPError as e:
            self._send(e.code, {"error": e.read().decode("utf-8", "replace")})
            return
        except Exception as e:  # 连不上上游：502，别让连接悬着
            self._send(502, {"error": repr(e)})
            return
        ct = r.headers.get("Content-Type", "application/json")
        self.send_response(r.status)
        self.send_header("Content-Type", ct)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        while True:
            chunk = r.read(4096)
            if not chunk:
                break
            self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")

    def do_GET(self):
        self._passthrough(self.path, method="GET")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except Exception:
            return self._send(400, {"error": "bad json"})
        is_chat = norm_path(self.path).endswith("/chat/completions")
        if not is_chat or body.get("stream"):
            return self._passthrough(self.path, raw, "POST")
        try:
            resp, _ = handle_chat(body)
            self._send(200, resp)
        except urllib.error.HTTPError as e:
            self._send(e.code, {"error": e.read().decode("utf-8", "replace")})
        except Exception as e:
            self._send(502, {"error": repr(e)})

    def log_message(self, fmt, *a):
        print("[proxy] " + fmt % a, flush=True)


def main():
    print("zcode-purge proxy -> %s  (codename=%s mode=%s)" % (UPSTREAM, CODENAME, MODE))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
