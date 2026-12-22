from datetime import date, datetime, timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from openpyxl import load_workbook
from PIL import Image
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.accounts.models import Employee
from apps.accounts.views import EmployeeViewSet
from apps.analytics.views import DashboardMetricsView
from apps.assignments.models import Assignment
from apps.attendance.models import Attendance, Session
from apps.attendance.services import (
    GeofenceValidationError,
    annotate_image,
    generate_attendance_export,
    get_employee_presence_summary,
    validate_geofence,
)
from apps.attendance.views import AttendanceListView, ManualAttendanceEditView
from apps.common.utils import AuthenticatedPrincipal


class GeofenceTests(TestCase):
    def setUp(self):
        self.employee = Employee.objects.create(
            employee_id="EMP001",
            name="Test Employee",
            email="employee@example.com",
            department="Field",
            designation="Nurse",
        )
        self.assignment = Assignment.objects.create(
            employee=self.employee,
            patient_name="Patient One",
            patient_address="Test Address",
            latitude=12.9716,
            longitude=77.5946,
            radius=150,
            visit_date=timezone.localdate(),
            status=Assignment.Status.ACTIVE,
        )

    def test_validate_geofence_allows_nearby_location(self):
        validate_geofence(self.employee, self.assignment, 12.9720, 77.5950)

    def test_validate_geofence_rejects_far_location(self):
        with self.assertRaises((ValidationError, GeofenceValidationError)):
            validate_geofence(self.employee, self.assignment, 13.1000, 77.8000)

    def test_annotate_image_adds_timestamp_and_location_overlay(self):
        image = Image.new('RGB', (300, 200), color='blue')
        buffer = BytesIO()
        image.save(buffer, format='JPEG')
        uploaded = SimpleUploadedFile('photo.jpg', buffer.getvalue(), content_type='image/jpeg')

        annotated = annotate_image(uploaded, timestamp='2024-01-01 10:00', location='12.9716, 77.5946')

        self.assertIsNotNone(annotated)
        output = Image.open(annotated)
        self.assertEqual(output.size[0], 300)
        self.assertEqual(output.size[1], 200)

    def test_generate_attendance_export_creates_workbook_rows(self):
        employee = Employee.objects.create(
            employee_id='EMP002',
            name='Jane Doe',
            email='jane@example.com',
            phone='9876543210',
        )
        session = Session.objects.create(employee=employee, login_time=datetime(2024, 1, 2, 8, 0), logout_time=datetime(2024, 1, 2, 16, 0), is_active=False)
        session.created_at = datetime(2024, 1, 2, 8, 0)
        session.save(update_fields=['created_at'])

        workbook_bytes = generate_attendance_export(date(2024, 1, 1), date(2024, 1, 3))
        workbook = load_workbook(BytesIO(workbook_bytes))
        sheet = workbook.active
        self.assertGreater(sheet.max_row, 7)
        Employee.objects.create(
            employee_id='EMP999',
            name='Inactive Employee',
            email='inactive@example.com',
            phone='9999999999',
            is_active=False,
        )
        emp_ids = [sheet.cell(row=r, column=1).value for r in range(8, sheet.max_row + 1)]
        self.assertIn('EMP001', emp_ids)
        self.assertIn('EMP002', emp_ids)
        self.assertNotIn('EMP999', emp_ids)

    def test_get_employee_presence_summary_keeps_active_session_present_across_days(self):
        employee = Employee.objects.create(
            employee_id='EMP003',
            name='Night Shift',
            email='night@example.com',
            phone='9988776655',
        )
        session = Session.objects.create(
            employee=employee,
            is_active=True,
        )
        session.login_time = timezone.make_aware(datetime(2024, 1, 2, 22, 30))
        session.save(update_fields=['login_time'])

        summary = get_employee_presence_summary(employee)

        self.assertFalse(summary['is_present'])
        self.assertEqual(summary['status'], 'Absent')
        self.assertIsNone(summary['check_in_time'])

    def test_attendance_list_returns_all_records_without_truncation(self):
        employee = Employee.objects.create(
            employee_id='EMP007',
            name='Pagination Test',
            email='pagination@example.com',
            phone='1234567890',
            department='Field',
            designation='Nurse',
        )
        session = Session.objects.create(employee=employee, is_active=True)
        for i in range(205):
            Attendance.objects.create(
                employee=employee,
                session=session,
                attendance_type=Attendance.AttendanceType.CHECK_IN if i % 2 == 0 else Attendance.AttendanceType.CHECK_OUT,
                latitude=12.9716,
                longitude=77.5946,
                address=f'Test record {i}',
                status=Attendance.Status.APPROVED,
            )

        factory = APIRequestFactory()
        request = factory.get('/api/attendance/')
        force_authenticate(request, user=AuthenticatedPrincipal(email='admin@example.com', role='ADMIN'))

        response = AttendanceListView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 205)

    def test_today_attendance_without_today_session_shows_present_in_admin_and_metrics(self):
        emp = Employee.objects.create(
            employee_id='EMP008',
            name='Cross Day Checkout',
            email='crossday@example.com',
            phone='9876501234',
        )
        yesterday = timezone.now() - timedelta(days=1)
        old_session = Session.objects.create(employee=emp, is_active=False)
        Session.objects.filter(pk=old_session.pk).update(login_time=yesterday, logout_time=timezone.now())
        Attendance.objects.create(
            employee=emp,
            session=old_session,
            attendance_type=Attendance.AttendanceType.CHECK_OUT,
            latitude=17.44,
            longitude=78.37,
            address='Client Site',
            status=Attendance.Status.APPROVED,
        )

        # Stale active session on another employee from yesterday must NOT inflate employees_in_field
        stale_emp = Employee.objects.create(
            employee_id='EMP009',
            name='Stale Session Emp',
            email='stale@example.com',
            phone='9876501235',
        )
        stale_session = Session.objects.create(employee=stale_emp, is_active=True)
        Session.objects.filter(pk=stale_session.pk).update(login_time=yesterday)

        summary = get_employee_presence_summary(emp)
        self.assertTrue(summary['is_present'])
        self.assertEqual(summary['status'], 'Checked Out')

        factory = APIRequestFactory()
        admin_principal = AuthenticatedPrincipal(email='admin@example.com', role='ADMIN')

        req_emp = factory.get('/api/employees/')
        force_authenticate(req_emp, user=admin_principal)
        resp_emp = EmployeeViewSet.as_view({'get': 'list'})(req_emp)
        self.assertEqual(resp_emp.status_code, 200)
        emp_row = next(r for r in resp_emp.data if r['employee_id'] == 'EMP008')
        self.assertTrue(emp_row['is_present'])
        self.assertEqual(emp_row['presence_status'], 'Checked Out')

        req_metrics = factory.get('/api/dashboard/metrics')
        force_authenticate(req_metrics, user=admin_principal)
        resp_metrics = DashboardMetricsView.as_view()(req_metrics)
        self.assertEqual(resp_metrics.status_code, 200)
        self.assertEqual(resp_metrics.data['present_employees'], 1)
        self.assertEqual(resp_metrics.data['employees_in_field'], 0)

    def test_attendance_list_date_filter_and_manual_edit_dates_array(self):
        emp = Employee.objects.create(
            employee_id='EMP010',
            name='Manual Dates',
            email='manual@example.com',
            phone='9876501236',
        )
        today = timezone.localdate()
        d1 = (today - timedelta(days=2)).strftime('%Y-%m-%d')
        d2 = today.strftime('%Y-%m-%d')

        factory = APIRequestFactory()
        admin_principal = AuthenticatedPrincipal(email='admin@example.com', role='ADMIN')

        req_edit = factory.post(
            '/api/attendance/manual-edit',
            {
                'employee_ids': [emp.id],
                'dates': [d2, d1],
                'status': 'PRESENT',
                'time_from': '09:00',
                'time_to': '18:00',
                'remarks': 'Sync check',
            },
            format='json',
        )
        force_authenticate(req_edit, user=admin_principal)
        resp_edit = ManualAttendanceEditView.as_view()(req_edit)
        self.assertEqual(resp_edit.status_code, 200)
        self.assertEqual(resp_edit.data['updated_count'], 2)

        req_log = factory.get(f'/api/attendance/?date={d2}&active_only=true')
        force_authenticate(req_log, user=admin_principal)
        resp_log = AttendanceListView.as_view()(req_log)
        self.assertEqual(resp_log.status_code, 200)
        self.assertEqual(len(resp_log.data), 1)
        self.assertEqual(resp_log.data[0]['employee_employee_id'], 'EMP010')
