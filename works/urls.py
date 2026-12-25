from django.urls import path

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('sw.js', views.service_worker, name='service_worker'),
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('sitemap.xml', views.sitemap_xml, name='sitemap_xml'),
    path('works/<slug:slug>/', views.detail, name='detail'),
    path('works/<slug:slug>/room/', views.room, name='room'),
    path('works/<slug:slug>/roudoku-text/', views.roudoku_text, name='roudoku_text'),
    path('impressions/', views.impressions_index, name='impressions'),
    path('impressions/post/', views.post_impression_from_index, name='post_impression_from_index'),
    path('readings/', views.readings_index, name='readings'),
    path('readings/post/', views.post_reading_from_index, name='post_reading_from_index'),
    path('works/<slug:slug>/readings/post/', views.post_reading, name='post_reading'),
    path('readings/<int:pk>/like/', views.toggle_reading_like, name='toggle_reading_like'),
    path('readings/<int:pk>/delete/', views.delete_reading, name='delete_reading'),
    path('readings/<int:pk>/play/', views.count_reading_play, name='count_reading_play'),
    path('rooms/', views.rooms_index, name='rooms'),
    path('rooms/narikiri/create/', views.create_narikiri_room, name='create_narikiri_room'),
    path('rooms/narikiri/<int:pk>/', views.narikiri_room_detail, name='narikiri_room'),
    path('rooms/narikiri/<int:pk>/join/', views.join_narikiri_room, name='join_narikiri_room'),
    path('rooms/narikiri/<int:pk>/leave/', views.leave_narikiri_room, name='leave_narikiri_room'),
    path('rooms/narikiri/<int:pk>/close/', views.close_narikiri_room, name='close_narikiri_room'),
    path('mypage/', views.mypage, name='mypage'),
    path('signup/', views.signup, name='signup'),
    path('impressions/<int:pk>/delete/', views.delete_impression, name='delete_impression'),
    path('works/<slug:slug>/fusen/', views.add_fusen, name='add_fusen'),
    path('fusen/<int:pk>/delete/', views.delete_fusen, name='delete_fusen'),
    path('works/<slug:slug>/bookmark/', views.set_bookmark, name='set_bookmark'),
    path('works/<slug:slug>/bookmark/delete/', views.delete_bookmark, name='delete_bookmark'),
]
