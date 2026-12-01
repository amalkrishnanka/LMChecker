from django.contrib import admin

from .models import RuleSetting


@admin.register(RuleSetting)
class RuleSettingAdmin(admin.ModelAdmin):
    list_display = ("code", "enabled", "category", "weight")
    list_editable = ("enabled", "category", "weight")
