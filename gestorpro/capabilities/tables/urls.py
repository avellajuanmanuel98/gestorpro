from django.urls import path

from .views import TabCancelView, TabChargeView, TabDetailView, TableListView, TabLinesView, TabOpenView

urlpatterns = [
    path('', TableListView.as_view(), name='tables'),
    path('tabs/', TabOpenView.as_view(), name='tables-tab-open'),
    path('tabs/<int:pk>/', TabDetailView.as_view(), name='tables-tab'),
    path('tabs/<int:pk>/lines/', TabLinesView.as_view(), name='tables-tab-lines'),
    path('tabs/<int:pk>/charge/', TabChargeView.as_view(), name='tables-tab-charge'),
    path('tabs/<int:pk>/cancel/', TabCancelView.as_view(), name='tables-tab-cancel'),
]
