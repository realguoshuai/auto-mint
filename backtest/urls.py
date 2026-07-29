from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import BacktestViewSet, BacktestTradeViewSet, BacktestEquityViewSet, BacktestPositionViewSet

router = DefaultRouter()
router.register(r'backtests', BacktestViewSet)
router.register(r'trades', BacktestTradeViewSet)
router.register(r'equity', BacktestEquityViewSet)
router.register(r'positions', BacktestPositionViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
