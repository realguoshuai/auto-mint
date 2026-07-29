from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    UserViewSet, user_login, user_register, user_logout,
    user_info, user_update, change_password
)

router = DefaultRouter()
router.register(r'users', UserViewSet)

urlpatterns = [
    path('', include(router.urls)),
    path('auth/login/', user_login, name='user_login'),
    path('auth/register/', user_register, name='user_register'),
    path('auth/logout/', user_logout, name='user_logout'),
    path('auth/info/', user_info, name='user_info'),
    path('auth/update/', user_update, name='user_update'),
    path('auth/password/', change_password, name='change_password'),
]