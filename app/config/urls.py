from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from dashboard import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/historico", views.api_historico, name="api_historico"),
    path("login/", auth_views.LoginView.as_view(redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]

from dashboard import icatu_views  # noqa: E402

urlpatterns += [
    path("icatu/", icatu_views.icatu, name="icatu"),
    path("api/icatu/detalhe", icatu_views.api_detalhe, name="api_icatu_detalhe"),
    path("api/icatu/acumulado", icatu_views.api_acumulado, name="api_icatu_acumulado"),
]
