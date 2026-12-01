from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from scanner.models import Scan

from .forms import LoginForm, ProfileForm, RegisterForm, StyledPasswordChangeForm, UserForm
from .models import Profile


class SignInView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("scanner:dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Welcome, {user.first_name or user.username}! Your account is ready.")
        return redirect("scanner:dashboard")
    return render(request, "accounts/register.html", {"form": form})


@login_required
def profile(request):
    prof, _ = Profile.objects.get_or_create(user=request.user)
    user_form = UserForm(instance=request.user)
    profile_form = ProfileForm(instance=prof)
    password_form = StyledPasswordChangeForm(request.user)

    if request.method == "POST":
        which = request.POST.get("form")
        if which == "details":
            user_form = UserForm(request.POST, instance=request.user)
            profile_form = ProfileForm(request.POST, instance=prof)
            if user_form.is_valid() and profile_form.is_valid():
                user_form.save()
                profile_form.save()
                messages.success(request, "Profile updated.")
                return redirect("accounts:profile")
        elif which == "password":
            password_form = StyledPasswordChangeForm(request.user, request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, "Password changed.")
                return redirect("accounts:profile")
        elif which == "delete_data":
            count = Scan.objects.filter(user=request.user).count()
            for scan in Scan.objects.filter(user=request.user):
                scan.delete()
            messages.success(request, f"Deleted {count} scan(s) and their reports.")
            return redirect("accounts:profile")

    return render(request, "accounts/profile.html", {
        "nav": "profile",
        "user_form": user_form,
        "profile_form": profile_form,
        "password_form": password_form,
        "scan_count": Scan.objects.filter(user=request.user).count(),
    })
