from rest_framework import serializers

from apps.accounts.models import Admin, Employee, SalaryCheckItem
from apps.attendance.models import Session
from apps.attendance.services import get_employee_presence_summary


class EmployeeSerializer(serializers.ModelSerializer):
    is_face_registered = serializers.SerializerMethodField()
    profile_photo = serializers.SerializerMethodField()

    is_present = serializers.SerializerMethodField()
    presence_status = serializers.SerializerMethodField()
    session_login_time = serializers.SerializerMethodField()
    session_logout_time = serializers.SerializerMethodField()
    session_duration_seconds = serializers.SerializerMethodField()
    active_session = serializers.SerializerMethodField()

    class Meta:
        model = Employee
        fields = [
            "id",
            "employee_id",
            "name",
            "email",
            "phone",
            "department",
            "designation",
            "profile_photo",
            "device_id",
            "is_active",
            "is_face_registered",
            "default_address",
            "default_latitude",
            "default_longitude",
            "default_radius",
            "shift_name",
            "shift_start_time",
            "shift_end_time",
            "weekly_off_days",
            "is_present",
            "presence_status",
            "session_login_time",
            "session_logout_time",
            "session_duration_seconds",
            "active_session",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["face_embedding", "created_at", "updated_at"]

    def _get_summary(self, obj: Employee) -> dict:
        if not hasattr(obj, "_cached_presence_summary"):
            obj._cached_presence_summary = get_employee_presence_summary(obj)
        return obj._cached_presence_summary

    def get_is_face_registered(self, obj: Employee) -> bool:
        has_emb = getattr(obj, "has_face_embedding", None)
        if has_emb is not None:
            return bool(has_emb or obj.profile_photo)
        if "face_embedding" in obj.__dict__:
            return bool(obj.face_embedding or obj.profile_photo)
        return bool(obj.profile_photo)

    def get_is_present(self, obj: Employee) -> bool:
        summary = self._get_summary(obj)
        return summary.get("is_present", False) or summary.get("status") in {"Present", "Checked Out"}

    def get_presence_status(self, obj: Employee) -> str:
        return self._get_summary(obj).get("status", "Absent")

    def get_session_login_time(self, obj: Employee):
        return self._get_summary(obj).get("check_in_time")

    def get_session_logout_time(self, obj: Employee):
        return self._get_summary(obj).get("check_out_time")

    def get_session_duration_seconds(self, obj: Employee):
        return self._get_summary(obj).get("session_duration_seconds", 0)

    def get_active_session(self, obj: Employee) -> bool:
        summary = self._get_summary(obj)
        return summary.get("status") == "Present"

    def get_profile_photo(self, obj: Employee) -> str:
        if obj.profile_photo and str(obj.profile_photo).startswith("http"):
            return str(obj.profile_photo)
        if hasattr(obj, "_cached_profile_photo"):
            return obj._cached_profile_photo or ""
        try:
            latest_att = obj.attendance_records.filter(attendance_type="CHECK_IN").exclude(photo_url="").order_by("-timestamp").first()
            if latest_att and latest_att.photo_url:
                return latest_att.photo_url
        except Exception:
            pass
        return ""

    def to_representation(self, instance: Employee):
        data = super().to_representation(instance)
        if hasattr(instance, "_cached_active_assignment"):
            active_assignment = instance._cached_active_assignment
        else:
            from apps.attendance.services import get_active_assignment
            active_assignment = get_active_assignment(instance)
        if active_assignment:
            data["active_assignment"] = {
                "id": active_assignment.id,
                "patient_name": active_assignment.patient_name,
                "patient_address": active_assignment.patient_address,
                "latitude": float(active_assignment.latitude),
                "longitude": float(active_assignment.longitude),
                "radius": active_assignment.radius,
            }
        else:
            data["active_assignment"] = None
        return data


class EmployeeCreateSerializer(serializers.ModelSerializer):
    default_radius = serializers.FloatField(required=False, allow_null=True)
    default_latitude = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)
    default_longitude = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)

    class Meta:
        model = Employee
        fields = [
            "employee_id",
            "name",
            "email",
            "phone",
            "department",
            "designation",
            "profile_photo",
            "device_id",
            "is_active",
            "default_address",
            "default_latitude",
            "default_longitude",
            "default_radius",
            "shift_name",
            "shift_start_time",
            "shift_end_time",
            "weekly_off_days",
        ]

    def to_internal_value(self, data):
        if hasattr(data, "copy"):
            data = data.copy()
        elif isinstance(data, dict):
            data = dict(data)
        for field in ("default_latitude", "default_longitude", "default_radius"):
            if field in data and data[field] == "":
                data[field] = None
        return super().to_internal_value(data)

    def validate_default_radius(self, value):
        if value is None:
            return 100
        f_val = float(value)
        if f_val <= 0:
            return 100
        # If <= 25, it is expressed in kilometers from the UI (e.g. 0.1km -> 100m, 1km -> 1000m, 2.5km -> 2500m)
        if f_val <= 25:
            return max(50, int(round(f_val * 1000)))
        return int(round(f_val))



class AdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Admin
        fields = ["id", "name", "email", "role", "created_at"]


class SalaryCheckItemSerializer(serializers.ModelSerializer):
    emp_id = serializers.CharField(source="display_emp_id", read_only=True)
    name = serializers.CharField(source="display_name", read_only=True)
    contact_no = serializers.CharField(source="display_phone", read_only=True)
    pic = serializers.CharField(source="display_photo", read_only=True)
    present_days = serializers.SerializerMethodField()
    total_days = serializers.SerializerMethodField()
    ot_perks = serializers.SerializerMethodField()
    salary = serializers.SerializerMethodField()
    is_paid = serializers.SerializerMethodField()

    class Meta:
        model = SalaryCheckItem
        fields = [
            "id",
            "employee",
            "is_custom",
            "custom_emp_id",
            "custom_name",
            "custom_phone",
            "custom_pic",
            "emp_id",
            "name",
            "contact_no",
            "pic",
            "present_days",
            "total_days",
            "fixed_salary",
            "ot_perks",
            "salary",
            "is_paid",
            "paid_at",
            "paid_months",
            "custom_present_days",
            "is_hidden",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def get_present_days(self, obj):
        month_key = self.context.get("month_key")
        if month_key and obj.custom_present_days and isinstance(obj.custom_present_days, dict) and month_key in obj.custom_present_days:
            try:
                return int(obj.custom_present_days[month_key])
            except (ValueError, TypeError):
                pass

        if obj.is_custom or not obj.employee_id:
            return 0
        attendance_map = self.context.get("attendance_map", {})
        return attendance_map.get(obj.employee_id, 0)

    def get_total_days(self, obj):
        return self.context.get("total_days", 31)

    def get_ot_perks(self, obj):
        month_key = self.context.get("month_key")
        if month_key and obj.ot_perks and isinstance(obj.ot_perks, dict) and month_key in obj.ot_perks:
            try:
                return float(obj.ot_perks[month_key])
            except (ValueError, TypeError):
                pass
        return 0.0

    def get_salary(self, obj):
        ot_perks = self.get_ot_perks(obj)

        if obj.is_custom:
            base = float(obj.fixed_salary if obj.fixed_salary > 0 else obj.salary)
            return round(base + ot_perks, 2)

        base = float(obj.fixed_salary if obj.fixed_salary > 0 else obj.salary)
        if base <= 0:
            return round(ot_perks, 2)

        total_days = self.get_total_days(obj)
        present_days = self.get_present_days(obj)

        if total_days <= 0 or present_days <= 0:
            return round(ot_perks, 2)

        earned = (base / total_days) * present_days
        return round(earned + ot_perks, 2)

    def get_is_paid(self, obj):
        month_key = self.context.get("month_key")
        if month_key:
            if obj.paid_months and isinstance(obj.paid_months, dict):
                return bool(obj.paid_months.get(month_key, False))
            return False
        return bool(obj.is_paid)
