from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import StockViewSet, MinuteBarViewSet, DailyBarViewSet, RealtimeQuoteViewSet

router = DefaultRouter()
router.register(r'stocks', StockViewSet)
router.register(r'minute-bars', MinuteBarViewSet)
router.register(r'daily-bars', DailyBarViewSet)
router.register(r'realtime', RealtimeQuoteViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
