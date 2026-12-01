from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from employee.models import Employee


class GetEmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = ["id", "full_name", "employee_profile"]

    def get_full_name(self, obj):
        return obj.get_full_name()


class LoginRequestSerializer(serializers.Serializer):
    """Simple request body for the login endpoint."""

    username = serializers.CharField(max_length=150, required=False)
    employee_id = serializers.CharField(
        max_length=50, required=False, help_text="Employee badge number. Supply username or employee_id."
    )
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    device_id = serializers.CharField(max_length=128, required=False)


class PasswordResetSerializer(serializers.Serializer):
    """Request body for changing the logged-in user's password."""

    old_password = serializers.CharField(trim_whitespace=False, write_only=True)
    new_password = serializers.CharField(min_length=8, trim_whitespace=False, write_only=True)
    confirm_password = serializers.CharField(min_length=8, trim_whitespace=False, write_only=True)

    def validate_old_password(self, value):
        user = self.context["user"]
        if not user.check_password(value):
            raise serializers.ValidationError(_("Old password is incorrect."))
        return value

    def validate(self, data):
        if data["new_password"] != data["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": _("Passwords do not match.")}
            )
        user = self.context["user"]
        try:
            validate_password(data["new_password"], user)
        except ValidationError as exc:
            raise serializers.ValidationError({"new_password": list(exc.messages)})
        return data
