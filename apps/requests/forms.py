from __future__ import annotations

from django import forms

from apps.hospitals.models import Hospital

from .models import BLOOD_TYPE_CHOICES, BloodRequest, Component

DEADLINE_CHOICES = [(60, "Within 1 hour"), (90, "Within 90 minutes"), (120, "Within 2 hours"), (240, "Within 4 hours"), (720, "Within 12 hours"), (1440, "Within 24 hours")]


class BloodRequestForm(forms.Form):
    hospital = forms.ModelChoiceField(queryset=Hospital.objects.order_by("name"))
    blood_group_needed = forms.ChoiceField(choices=BLOOD_TYPE_CHOICES, label="Patient blood type")
    component = forms.ChoiceField(choices=Component.choices)
    units_needed = forms.IntegerField(min_value=1, max_value=20, initial=2, label="Units needed")
    urgency = forms.ChoiceField(choices=BloodRequest.Urgency.choices, initial="HIGH")
    deadline_minutes = forms.TypedChoiceField(choices=DEADLINE_CHOICES, coerce=int, initial=120, label="Needed")
