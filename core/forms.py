from django import forms

from .models import TestRecord


class TestRecordForm(forms.ModelForm):
    """Form for creating a TestRecord from the home page."""

    class Meta:
        model = TestRecord
        fields = ["name", "email", "message"]
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "placeholder": "Ada Lovelace",
                    "autocomplete": "name",
                    "maxlength": 100,
                }
            ),
            "email": forms.EmailInput(
                attrs={
                    "placeholder": "ada@example.com",
                    "autocomplete": "email",
                    "maxlength": 254,
                }
            ),
            "message": forms.Textarea(
                attrs={"rows": 4, "placeholder": "Let me know what you think..."}
            ),
        }
