from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('django.contrib.auth.urls')),
    path('', include('works.urls')),
    # 手書き感想の画像配信。DEBUG の値によらず動くよう常に追加する
    # （serve はパスの外へのアクセスを防ぐ）。
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
