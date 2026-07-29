from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import StrategyViewSet, StrategyStockViewSet, SignalViewSet

router = DefaultRouter()
router.register(r'strategies', StrategyViewSet)
router.register(r'strategy-stocks', StrategyStockViewSet)
router.register(r'signals', SignalViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
