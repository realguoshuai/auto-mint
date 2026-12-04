"""
URL configuration for backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/4.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
import mimetypes
from django.conf import settings
from django.contrib import admin
from django.http import HttpResponse
from django.urls import include, path, re_path
from django.views.static import serve

mimetypes.add_type('application/javascript', '.js')
mimetypes.add_type('text/css', '.css')
mimetypes.add_type('image/svg+xml', '.svg')


def _serve_frontend(request, path_tail=''):
    """托管已构建的 Vue SPA（存在静态文件则返回文件，其余路径回退 index.html）。"""
    dist_dir = getattr(settings, 'FRONTEND_DIST_DIR', None)
    if not dist_dir or not dist_dir.exists():
        return HttpResponse('Auto-Mint 后端运行中，前端未构建（请运行 npm run build）。', content_type='text/plain; charset=utf-8')
    rel = (path_tail or '').lstrip('/')
    if rel:
        candidate = (dist_dir / rel).resolve()
        try:
            candidate.relative_to(dist_dir.resolve())
            if candidate.is_file():
                return serve(request, rel, document_root=str(dist_dir))
        except ValueError:
            pass
    index_file = dist_dir / 'index.html'
    if not index_file.exists():
        return HttpResponse('缺少 frontend/dist/index.html', status=404)
    return HttpResponse(index_file.read_bytes(), content_type='text/html; charset=utf-8')


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('data.urls')),
    path('api/', include('strategy.urls')),
    path('api/', include('backtest.urls')),
    path('api/', include('trading.urls')),
    path('api/', include('account.urls')),
    re_path(r'^(?!api/|admin/)(?P<path_tail>.*)$', _serve_frontend),
]
