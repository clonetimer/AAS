"""Real DashboardHandler/HomeAuth HTTP fixture, isolated root, no algorithm workers."""
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
import threading
from types import SimpleNamespace
from scripts.server.handlers import DashboardHandler
from scripts.server.home_auth import HomeAuth

@contextmanager
def design_http_server(root):
    app=SimpleNamespace(ROOT=Path(root),STATIC_DIR=Path(__file__).resolve().parents[1]/'web/visualization',HOME_AUTH=HomeAuth(root))
    app.json_response=lambda handler,data,status=200:handler._send_auth_response(data,status)
    from scripts.server.task_runtime import TaskRuntime
    runtime=TaskRuntime.for_root(Path(root))
    for name in ('create_task','bind_task_thread','update_task_progress','complete_task','get_public_task_status','request_cancel_task','is_cancel_requested','set_task_cancellable'):
        setattr(app,name,getattr(runtime,name))
    server=ThreadingHTTPServer(('127.0.0.1',0),DashboardHandler)
    server.aas_application=app
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield 'http://127.0.0.1:'+str(server.server_port),app
    finally:
        server.shutdown();thread.join(timeout=10);server.server_close()
