"""Loopback-only research reader."""

import os, sys, json, re, time, secrets, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import mistune

os.chdir(Path(__file__).resolve().parent)
if sys.stdout is None:
    sys.stdout = sys.stderr = open(os.devnull, "w")
import gpt

root = Path("reports")
root.mkdir(exist_ok=True)
token = secrets.token_urlsafe(24)
lock = threading.Lock()
state = {"busy": False}
last = time.monotonic()
md = mistune.create_markdown(escape=True, plugins=["table"])


def progress(line):
    if line.startswith("第 "):
        state["message"] = line.replace("等待 Codex", "正在分析")
    if line.startswith("[调用工具]"):
        name = line.split()[1]
        state["message"] = {
            "get_market_overview": "获取指数行情",
            "search_stock": "匹配股票名称",
            "compare_stocks": "核对交易日与价格",
            "get_recent_news": "检索新闻",
            "get_basic_info": "查询公司资料",
            "get_price_stats": "计算行情指标",
        }.get(name, "处理数据")


def work(question):
    try:
        folder = gpt.run(question, progress=progress)
        state["done"] = folder.name
    except Exception as e:
        state["error"] = (
            str(e)[:220]
            if isinstance(e, (RuntimeError, ValueError))
            else f"请求失败（{type(e).__name__}），请检查网络或登录后重试"
        )
    finally:
        state["busy"] = False
        lock.release()


def history():
    return [
        {
            "id": p.parent.name,
            "title": p.read_text(encoding="utf8").splitlines()[0].lstrip("# "),
        }
        for p in sorted(root.glob("*/report.md"), reverse=True)
        if re.fullmatch(r"\d{8}-\d{6}-\d{6}", p.parent.name)
        and (p.parent / "report.html").exists()
    ]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'nonce-"
            + token
            + "'; style-src 'unsafe-inline'; img-src 'self'; object-src 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        if self.headers.get("Host") != host or not self.path.startswith(
            "/" + token + "/"
        ):
            return None
        return self.path.split("/", 2)[2]

    def do_GET(self):
        global last
        route = self.route()
        if route is None:
            return self.send_error(404)
        last = time.monotonic()
        if not route:
            return self.send(
                Path("ui.html")
                .read_text(encoding="utf8")
                .replace("NONCE_VALUE", token)
                .encode(),
                "text/html",
            )
        if route == "state":
            return self.send(state.copy())
        if route == "history":
            return self.send(history())
        match = re.fullmatch(
            r"(\d{8}-\d{6}-\d{6})/(view|tools.json|run.txt|report.md|prices-\d+\.(?:svg|csv))",
            route,
        )
        if not match:
            return self.send_error(404)
        folder = root / match[1]
        if match[2] == "view":
            raw = (folder / "report.md").read_text(encoding="utf8")
            body = raw.split("\n\n", 2)[-1].split("## 本地核算")[0]
            body = re.sub(r"(?m)^#+ +【(.+?)】", r"## \1", body)
            return self.send(
                dict(
                    html=md(body), charts=[f.name for f in folder.glob("prices-*.svg")]
                )
            )
        path = folder / match[2]
        if not path.is_file():
            return self.send_error(404)
        self.send(
            path.read_bytes(),
            {
                ".svg": "image/svg+xml",
                ".csv": "text/csv",
                ".json": "application/json",
            }.get(path.suffix, "text/plain"),
        )

    def do_POST(self):
        if self.route() != "ask" or self.headers.get("Origin") != "http://" + host:
            return self.send_error(403)
        n = int(self.headers.get("Content-Length", "0"))
        if not 0 < n <= 5000:
            return self.send_error(400)
        q = self.rfile.read(n).decode().strip()
        if not q or len(q) > 800:
            return self.send_error(400)
        if not lock.acquire(False):
            return self.send_error(409)
        state.clear()
        state.update(busy=True, question=q, message="准备分析")
        threading.Thread(target=work, args=(q,), daemon=True).start()
        self.send({"ok": True})


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 3
    host = "127.0.0.1:" + str(server.server_port)
    url = "http://" + host + "/" + token + "/"
    if "--test" in sys.argv:
        print(url, flush=True)
    else:
        webbrowser.open(url)
    while state.get("busy") or time.monotonic() - last < 300:
        server.handle_request()
