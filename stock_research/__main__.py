"""Loopback-only dashboard and command line controls."""

import argparse
import json
import socket
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .research import PushNotifier, ResearchApp
from .settings import BASE_URL, PORT, PROJECT, load_settings, local_env


APP_ID = "stock-research-paper-v1"
STATIC = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "application/javascript"),
}


class DashboardServer(ThreadingHTTPServer):
    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "StockResearch/1.0"
    sys_version = ""

    def log_message(self, format, *args):
        pass

    def _respond(self, data, mime, status):
        self.send_response(status)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", (
            "default-src 'self'; connect-src 'self'; img-src 'self' data:; "
            "style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        ))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._respond(data, "application/json", status)

    def _local(self):
        if self.headers.get("Host") != f"127.0.0.1:{PORT}":
            self._json({"error": "请使用本机 127.0.0.1 地址。"}, 403)
            return False
        return True

    def do_GET(self):
        if not self._local():
            return
        app = self.server.app
        path = self.path.partition("?")[0]
        if path == "/api/health":
            self._json({"app": APP_ID, "mode": app.mode})
        elif path == "/api/status":
            self._json(app.status())
        elif path == "/api/backtest":
            with app.lock:
                result = app.backtest
            self._json(result)
        elif path in STATIC:
            filename, mime = STATIC[path]
            try:
                data = (PROJECT / "web" / filename).read_bytes()
            except OSError:
                self._json({"error": "页面文件缺失。"}, 404)
            else:
                self._respond(data, mime, 200)
        else:
            self._json({"error": "页面不存在。"}, 404)

    def do_POST(self):
        if not self._local():
            return
        origin = self.headers.get("Origin")
        local_cli = self.headers.get("X-Stock-Research") == APP_ID
        if origin != BASE_URL and not (origin is None and local_cli):
            self._json({"error": "仅接受本机工作台的请求。"}, 403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= 1024 or self.headers.get_content_type() != "application/json":
            self._json({"error": "请求须为 JSON。"}, 400)
            return
        try:
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            body = None
        if body != {}:
            self._json({"error": "请求体须为 {}。"}, 400)
            return
        if self.path == "/api/backtest":
            started = self.server.app.start_backtest()
            self._json({"running": True, "started": started}, 202)
        elif self.path == "/api/shutdown" and local_cli:
            self._json({"stopping": True})
            Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({"error": "页面不存在。"}, 404)


def stop_server() -> None:
    request = Request(f"{BASE_URL}/api/shutdown", data=b"{}", headers={
        "Content-Type": "application/json", "X-Stock-Research": APP_ID,
    })
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
            if not json.load(response).get("stopping"):
                raise ValueError("端口上的服务不是小额波段研究助手。")
    except HTTPError as error:
        raise ValueError(f"本地助手未接受停止请求（HTTP {error.code}）。") from None
    except URLError:
        print("本地助手未运行。")
    else:
        print("已请求停止本地助手。")


def main() -> int:
    parser = argparse.ArgumentParser(description="美股小额波段研究助手，仅模拟。")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--stop", action="store_true", help="停止本地后台助手")
    actions.add_argument("--test-notification", action="store_true", help="发送一条 Pushover 测试消息给自己的手机")
    actions.add_argument("--backtest-only", action="store_true", help="执行和保存一次回测，完成后退出")
    parser.add_argument("--csv", type=Path, help="临时用指定的历史 CSV，覆盖配置的数据来源")
    args = parser.parse_args()
    if args.csv is not None and (args.stop or args.test_notification):
        parser.error("--csv 仅用于回测或本地网页。")
    try:
        if args.stop:
            stop_server()
        elif args.test_notification:
            PushNotifier(local_env()).send("小额波段研究 · 测试", "本机助手的测试通知。没有任何交易操作。")
            print("Pushover 已接受测试通知。")
        else:
            settings = load_settings()
            if args.csv is not None:
                settings = replace(settings, mode="csv", csv_path=args.csv.resolve())
            app = ResearchApp(settings, local_env())
            if args.backtest_only:
                summary = app.run_once()
                print(json.dumps(summary, ensure_ascii=False, indent=2))
                return 0 if summary["results"] else 1
            with DashboardServer(("127.0.0.1", PORT), DashboardHandler) as server:
                server.app = app
                server.app.start()
                print(f"小额波段研究助手 · {BASE_URL} · {settings.mode}", flush=True)
                try:
                    server.serve_forever()
                except KeyboardInterrupt:
                    pass
                finally:
                    server.app.stop()
    except (OSError, ValueError) as error:
        print(f"启动或操作失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
