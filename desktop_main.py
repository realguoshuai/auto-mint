"""Auto-Mint Windows 桌面/便携统一启动入口。

默认模式（双击无黑框原生 WebView2 窗口）：
  1. 确保 DATA_DIR（默认 D:\\Apps\\auto-mint\\data）与 logs 目录存在；无控制台模式下将 stdout/stderr 重定向到 logs\\app.log
  2. 将本机平安 miniQMT / PYTHONPATH 外部包路径注入 sys.path（支持实盘 xtquant）
  3. 自动执行 Django 数据库迁移
  4. 启动本机 ThreadedWSGIServer 托管 API + Vue 前端
  5. 等待端口就绪后在同进程拉起 pywebview (Edge WebView2) 原生桌面窗口（关闭窗口即干净退出）

扩展模式：
  AutoMint.exe --daemon [run_daemon参数...]   直接运行无人值守守护进程
  AutoMint.exe --cli <manage.py子命令...>      执行任意 Django 管理命令
"""
import argparse
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path


def _setup_stdio_for_windowed(log_dir):
    """在 PyInstaller --windowed 无控制台模式下，将空的 stdout/stderr 重定向到日志文件。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    os.makedirs(log_dir, exist_ok=True)
    log_file = open(os.path.join(str(log_dir), 'app.log'), 'a', encoding='utf-8', buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


def _inject_external_qmt_paths():
    """保留并补全外部 QMT 客户端 Python 包路径，使打包版也能导入 xtquant。"""
    candidates = []
    env_py = os.environ.get('PYTHONPATH', '')
    if env_py:
        candidates.extend(p for p in env_py.split(os.pathsep) if p)
    qmt_py = os.environ.get('QMT_PYTHON_PATH', '')
    if qmt_py:
        candidates.append(qmt_py)
    candidates.extend([
        r'D:\平安证券QMT\bin.x64\Lib\site-packages',
        r'D:\平安证券QMT\bin.x64',
    ])
    for p in candidates:
        if p and os.path.isdir(p) and p not in sys.path:
            sys.path.append(p)


def _find_available_port(host='127.0.0.1', preferred=8000):
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def _wait_for_server_ready(url, timeout=30.0):
    """直连本机端口（绕过系统代理）轮询等待 HTTP 就绪，避免窗口首帧报连接拒绝。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=1.0) as resp:
                if getattr(resp, 'status', 200) < 500:
                    return True
        except Exception:
            time.sleep(0.15)
    return False


def _run_desktop_window(url, data_dir):
    """同进程启动 Edge WebView2 原生桌面窗口，阻塞至用户关闭窗口。"""
    import webview

    storage_dir = os.path.join(str(data_dir), 'webview_data')
    os.makedirs(storage_dir, exist_ok=True)
    webview.create_window(
        'Auto-Mint',
        url=url,
        width=1360,
        height=860,
        min_size=(960, 640),
    )
    webview.start(
        gui='edgechromium',
        private_mode=False,
        storage_path=storage_dir,
    )


def _bootstrap_django():
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
    _inject_external_qmt_paths()

    import django
    from django.conf import settings
    from django.core.management import call_command

    Path(settings.DATA_DIR).mkdir(parents=True, exist_ok=True)
    Path(settings.LOG_DIR).mkdir(parents=True, exist_ok=True)
    _setup_stdio_for_windowed(settings.LOG_DIR)

    django.setup()
    call_command('migrate', interactive=False, verbosity=0)
    return settings


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--daemon', action='store_true')
    parser.add_argument('--cli', action='store_true')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--no-browser', action='store_true')
    known, rest = parser.parse_known_args(sys.argv[1:])

    settings = _bootstrap_django()

    if known.cli:
        from django.core.management import execute_from_command_line
        execute_from_command_line(['manage.py'] + rest)
        return

    if known.daemon:
        from django.core.management import call_command
        call_command('run_daemon', *rest)
        return

    from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
    from django.core.wsgi import get_wsgi_application

    host = '127.0.0.1'
    port = _find_available_port(host, known.port)
    url = f'http://{host}:{port}'
    print(f'Auto-Mint 服务启动: {url} (数据目录: {settings.DATA_DIR})', flush=True)

    server = ThreadedWSGIServer((host, port), WSGIRequestHandler)
    server.daemon_threads = True
    server.set_app(get_wsgi_application())

    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        if not known.no_browser:
            _wait_for_server_ready(url)
            _run_desktop_window(url, settings.DATA_DIR)
            print('Auto-Mint 窗口已关闭，正在退出服务。', flush=True)
            return
        while srv_thread.is_alive():
            srv_thread.join(timeout=1.0)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == '__main__':
    main()
