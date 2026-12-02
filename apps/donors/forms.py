"""Donor registration and profile forms."""
from __future__ import annotations

from datetime import date

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone

from apps.accounts.models import User
from apps.simulator.city import AREAS

from .models import Donor

AVAILABILITY_PRESETS: dict[str, tuple[str, list[dict]]] = {
    "anytime": ("Anytime, day or night", [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "00:00", "end": "23:59"}]),
    "evenings": ("Weekday evenings and weekends", [{"days": [0, 1, 2, 3, 4], "start": "18:00", "end": "23:00"}, {"days": [5, 6], "start": "08:00", "end": "22:00"}]),
    "weekends": ("Weekends only", [{"days": [5, 6], "start": "07:00", "end": "21:00"}]),
    "mornings": ("Early mornings (6–10 am)", [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "06:00", "end": "10:00"}]),
    "office": ("Weekday office hours", [{"days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00"}]),
}

# (key, label, deferral length in days)
SELF_DEFERRALS: list[tuple[str, str, int]] = [
    ("tattoo", "Tattoo, piercing or acupuncture in the last 6 months", 180),
    ("antibiotics", "Currently taking antibiotics", 14),
    ("fever", "Fever, cold or infection in the last 2 weeks", 14),
    ("malaria_travel", "Travel to a malaria-endemic area in the last 3 months", 90),
    ("dental", "Dental extraction or surgery in the last week", 7),
    ("pregnancy", "Pregnant, or gave birth / breastfeeding in the last 12 months", 365),
]

AREA_CHOICES = [(a[0], a[0]) for a in sorted(AREAS)]


def match_preset(windows: list[dict]) -> str:
    for key, (_, w) in AVAILABILITY_PRESETS.items():
        if w == windows:
            return key
    return "anytime"


class HealthFieldsMixin(forms.Form):
    blood_group = forms.ChoiceField(choices=Donor.ABO.choices)
    rh = forms.ChoiceField(choices=Donor.Rh.choices, label="Rh factor")
    is_bombay_phenotype = forms.BooleanField(required=False, label="I have been told I have the Bombay (Oh) blood group")
    dob = forms.DateField(label="Date of birth", widget=forms.DateInput(attrs={"type": "date"}))
    sex = forms.ChoiceField(choices=Donor.Sex.choices)
    weight_kg = forms.FloatField(min_value=20, max_value=250, label="Weight (kg)")
    last_donation_date = forms.DateField(required=False, label="Last donation date", widget=forms.DateInput(attrs={"type": "date"}))
    deferrals = forms.MultipleChoiceField(choices=[(k, l) for k, l, _ in SELF_DEFERRALS], required=False, widget=forms.CheckboxSelectMultiple)

    def clean_last_donation_date(self):
        d = self.cleaned_data.get("last_donation_date")
        if d and d > timezone.localdate():
            raise forms.ValidationError("Date can't be in the future.")
        return d


class DonorRegistrationForm(HealthFieldsMixin):
    first_name = forms.CharField(max_length=60)
    last_name = forms.CharField(max_length=60, required=False)
    username = forms.RegexField(regex=r"^[\w.@+-]{3,30}$", max_length=30, error_messages={"invalid": "3–30 letters, numbers or . @ + - _"})
    phone = forms.RegexField(regex=r"^\+?\d{10,13}$", max_length=14, error_messages={"invalid": "Enter a 10-digit mobile number."})
    password = forms.CharField(widget=forms.PasswordInput, min_length=8)

    area = forms.ChoiceField(choices=AREA_CHOICES, label="Area you live in")
    lat = forms.FloatField(required=False, widget=forms.HiddenInput)
    lng = forms.FloatField(required=False, widget=forms.HiddenInput)
    preferred_language = forms.ChoiceField(choices=Donor.Language.choices, label="Language")
    preferred_channel = forms.ChoiceField(choices=Donor.Channel.choices, label="How should we reach you?")
    availability = forms.ChoiceField(choices=[(k, v[0]) for k, v in AVAILABILITY_PRESETS.items()], initial="evenings")
    consent = forms.BooleanField(
        label="I agree to be contacted about verified blood requests, and I understand that a medical team decides whether I can donate.",
        error_messages={"required": "Consent is needed to receive requests."},
    )

    def clean_username(self):
        u = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError("That username is taken.")
        return u

    def clean_password(self):
        pw = self.cleaned_data["password"]
        validate_password(pw)
        return pw

    def clean_dob(self):
        dob = self.cleaned_data["dob"]
        today = timezone.localdate()
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        if age < 18:
            raise forms.ValidationError("You must be 18 or older to register as a donor.")
        if dob < date(1900, 1, 1):
            raise forms.ValidationError("Check the date of birth.")
        return dob


class DonorProfileForm(forms.ModelForm):
    availability = forms.ChoiceField(choices=[(k, v[0]) for k, v in AVAILABILITY_PRESETS.items()])
    add_deferral = forms.ChoiceField(choices=[("", "No new deferral")] + [(k, l) for k, l, _ in SELF_DEFERRALS], required=False, label="Declare a new deferral")

    class Meta:
        model = Donor
        fields = ["preferred_language", "preferred_channel", "last_donation_date", "weight_kg", "is_active", "consent_given"]
        labels = {"is_active": "Available for requests", "consent_given": "I consent to be contacted about verified requests", "weight_kg": "Weight (kg)"}
        widgets = {"last_donation_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
