from django.shortcuts import redirect, render

from compliance.rules import RULES


def landing(request):
    return render(request, "core/landing.html", {"rules": RULES})
