"""桌面启动器与 SPA 托管回归测试（复现无控制台 sys.stdout=None 与原生 WebView2 生命周期）。

运行：
    venv\\Scripts\\python.exe manage.py test trading.tests.test_desktop_entry
"""
import os
import sys
import tempfile
from unittest import mock

from django.test import SimpleTestCase, TestCase

import desktop_main


class DesktopWindowedModeTest(SimpleTestCase):
    def test_windowed_none_stdio_redirected_to_log(self):
        # 复现 PyInstaller --windowed 下 sys.stdout/stderr 为 None 导致 print/Django 崩溃
        with tempfile.TemporaryDirectory() as tmp:
            orig_out, orig_err = sys.stdout, sys.stderr
            try:
                sys.stdout = None
                sys.stderr = None
                desktop_main._setup_stdio_for_windowed(tmp)
                self.assertIsNotNone(sys.stdout)
                self.assertIsNotNone(sys.stderr)
                print('windowed-smoke-line')
                sys.stdout.flush()
                log_path = os.path.join(tmp, 'app.log')
                self.assertTrue(os.path.exists(log_path))
                fh = sys.stdout
                sys.stdout = orig_out
                sys.stderr = orig_err
                fh.close()
            finally:
                sys.stdout = orig_out
                sys.stderr = orig_err

    def test_wait_for_server_ready_retries_until_200(self):
        calls = {'probes': 0}

        class _Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): pass

        class _FakeOpener:
            def open(self, url, timeout=1.0):
                calls['probes'] += 1
                if calls['probes'] < 2:
                    raise OSError('not ready yet')
                return _Resp()

        with mock.patch('urllib.request.build_opener', return_value=_FakeOpener()), \
                mock.patch('time.sleep'):
            ready = desktop_main._wait_for_server_ready('http://127.0.0.1:18099', timeout=5.0)

        self.assertTrue(ready)
        self.assertEqual(calls['probes'], 2)

    def test_native_webview_window_blocks_until_closed_no_external_edge_handoff(self):
        # 复现旧版依赖外部 msedge.exe Popen.wait() 提前退出导致 127.0.0.1 ERR_CONNECTION_REFUSED 的根因：
        # 新版必须通过同进程 pywebview (edgechromium) 创建原生窗口并阻塞到窗口关闭
        events = []
        fake_webview = mock.MagicMock()
        fake_webview.create_window.side_effect = lambda *a, **kw: events.append(('create', a, kw))
        fake_webview.start.side_effect = lambda *a, **kw: events.append(('start', a, kw))

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(sys.modules, {'webview': fake_webview}):
                desktop_main._run_desktop_window('http://127.0.0.1:18099', tmp)

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0][0], 'create')
        self.assertEqual(events[0][1][0], 'Auto-Mint')
        self.assertEqual(events[0][2]['url'], 'http://127.0.0.1:18099')
        self.assertEqual(events[1][0], 'start')
        self.assertEqual(events[1][2]['gui'], 'edgechromium')
        self.assertFalse(events[1][2]['private_mode'])
        self.assertTrue(events[1][2]['storage_path'].endswith('webview_data'))


class SpaServingTest(TestCase):
    def test_root_and_history_route_serve_frontend_html(self):
        resp_root = self.client.get('/')
        self.assertEqual(resp_root.status_code, 200)
        self.assertIn(b'id="app"', resp_root.content)

        resp_login = self.client.get('/login')
        self.assertEqual(resp_login.status_code, 200)
        self.assertIn(b'id="app"', resp_login.content)
