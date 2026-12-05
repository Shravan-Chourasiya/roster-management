from django.core.exceptions import ValidationError
from django.db import models


class TestRecord(models.Model):
    """A message submitted through the home page form."""

    name = models.CharField(max_length=100, verbose_name="name")
    email = models.EmailField(max_length=254, verbose_name="email")
    message = models.TextField(verbose_name="message")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        # Newest records first everywhere the model is queried.
        ordering = ["-created_at", "-id"]
        verbose_name = "test record"
        verbose_name_plural = "test records"

    def __str__(self):
        return f"{self.name} <{self.email}>"

    def clean(self):
        """Normalise whitespace and reject values made up only of whitespace.

        Truly empty values are already reported by the fields' required
        constraint, so only the whitespace-only case is added here.
        """
        super().clean()
        errors = {}

        for field_name in ("name", "email", "message"):
            raw = getattr(self, field_name) or ""
            value = raw.strip()
            setattr(self, field_name, value)
            if value == "" and raw != "":
                errors[field_name] = (
                    f"{field_name.capitalize()} cannot contain only whitespace."
                )

        if errors:
            raise ValidationError(errors)
