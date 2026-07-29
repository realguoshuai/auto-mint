from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import AccountViewSet, OrderViewSet, TradeViewSet, PositionViewSet, DailyPnLViewSet, ExitRuleViewSet

router = DefaultRouter()
router.register(r'accounts', AccountViewSet)
router.register(r'orders', OrderViewSet)
router.register(r'trades', TradeViewSet)
router.register(r'positions', PositionViewSet)
router.register(r'daily-pnl', DailyPnLViewSet)
router.register(r'exit-rules', ExitRuleViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
