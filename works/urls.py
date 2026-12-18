from django.urls import path

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('sitemap.xml', views.sitemap_xml, name='sitemap_xml'),
    path('works/<slug:slug>/', views.detail, name='detail'),
    path('works/<slug:slug>/room/', views.room, name='room'),
    path('impressions/', views.impressions_index, name='impressions'),
    path('rooms/', views.rooms_index, name='rooms'),
    path('mypage/', views.mypage, name='mypage'),
    path('signup/', views.signup, name='signup'),
    path('impressions/<int:pk>/delete/', views.delete_impression, name='delete_impression'),
    path('works/<slug:slug>/fusen/', views.add_fusen, name='add_fusen'),
    path('fusen/<int:pk>/delete/', views.delete_fusen, name='delete_fusen'),
    path('works/<slug:slug>/bookmark/', views.set_bookmark, name='set_bookmark'),
    path('works/<slug:slug>/bookmark/delete/', views.delete_bookmark, name='delete_bookmark'),
]
